"""Reference model of doctor@v3 (roadmap V1-16).

A pure model of the closed finding registry, the read-only checks over a project tree plus injected facts,
the message and remediation texts, the ordering, the `complete` flag and the exit class. It reads files only
(no network, no child process, no write) and holds no product name. The goldens of
docs/specs/doctor/v3/fixtures are produced by this module (scripts/spec/check-doctor-fixtures.py goldens).
"""
import json
import re
from pathlib import Path

from spec_paths import REPO, TOOL_CATALOG

OBSERVED_AT = "2026-12-13T12:00:00Z"
OWNED_REGISTRY = json.loads((TOOL_CATALOG / "catalog/v1-05-features.json").read_text())["registry"]
OWNED = {f["id"]: f for f in json.loads((TOOL_CATALOG / "catalog/v1-05-features.json").read_text())["features"]}

# ---------------------------------------------------------------- registry
# code: severity, needs, exit (class of a failed error; None for warning/info), topic, action text, group
# needs: project | process | container | network | host (operator context only)
HARNESS_STATIC = [
    ("launch_config_invalid", "warning", "The harnesses section does not match its schema and was ignored."),
    ("harness_invalid_id", "warning", "An identifier in the harness order or launch list is not valid."),
    ("harness_not_in_catalog", "warning", "A harness identifier is valid but is not in the catalog."),
    ("launch_requested_not_installed", "warning", "A requested harness has no selected Feature."),
    ("installed_not_launched", "info", "A harness Feature is selected but not requested."),
    ("order_entry_disabled", "info", "A harness is in the order with enabled false."),
    ("host_only_no_pane", "info", "A host-only harness never has a pane."),
    ("version_unsupported", "warning", "The harness version option is not the pinned version."),
    ("home_user_unknown", "info", "The definition names no valid remote or container user."),
    ("home_not_persistent", "warning", "No mount persists the home directory."),
    ("home_not_inspected", "info", "The home mount cannot be read from a Compose definition."),
    ("home_read_only", "warning", "The home mount is read-only."),
    ("sensitive_request_present", "warning", "The definition asks for sensitive delivery."),
]
HARNESS_PROBE = [
    ("binary_missing", "warning", "A selected harness executable is absent."),
    ("binary_not_executable", "warning", "A harness executable is not an executable regular file."),
    ("binary_version_mismatch", "warning", "A harness reports a version other than its pin."),
    ("home_copy_present", "info", "A file named like a harness executable exists in the home bin directory."),
    ("runtime_endpoint_visible", "warning", "A container runtime endpoint is visible inside the workspace."),
]

# (code, severity, needs, exit, topic, action)
_CORE = [
    ("project.definition", "error", "project", 2, "doctor", "Create or repair the Dev Container definition so that it is one valid JSON-with-comments object."),
    ("project.build-inputs", "error", "project", 2, "doctor", "Add the Dockerfile or Compose file that the definition names, or remove the reference."),
    ("project.legacy-v0", "info", "project", None, "doctor", "Keep the old v0 files in place; aibox v1 does not read them and does not change them."),
    ("settings.resolve", "error", "process", 2, "doctor", "Correct the named setting in the layer that the finding names, then run doctor again."),
    ("settings.shadowed", "info", "process", None, "doctor", "No action is needed; remove the lower-layer value if it misleads you."),
    ("customization.schema", "error", "project", 2, "doctor", "Edit customizations.aibox so that it matches the published schema; remove the named member or fix its value."),
    ("feature.reference", "error", "project", 2, "features", "Write each Feature reference as a registry reference or as a ./ path below the .devcontainer directory, and create the named directory."),
    ("feature.manifest", "error", "project", 2, "features", "Give the project-local Feature a valid devcontainer-feature.json whose id equals its directory name and whose option defaults are in their enums."),
    ("feature.options", "error", "project", 2, "tools", "Set only the options that the Feature declares, with a value of the declared type and one of the declared enum values."),
    ("feature.dependencies", "error", "project", 2, "adapt-feature", "Point each dependsOn entry at a registry reference or at a ./ Feature that exists, and remove cycles."),
    ("feature.adaptation", "error", "project", 2, "adapt-feature", "Make the version list in lib/catalog.sh, the enum in devcontainer-feature.json and the pinned digests in install.sh agree for every version and architecture."),
    ("feature.ownership", "info", "project", None, "adapt-feature", "Replace the generated-file header of your copy with a note that you own the file now."),
    ("feature.lock", "warning", "project", 6, "features", "Create or refresh the Feature lock file with the pinned Dev Container CLI, review it, and commit it."),
    ("feature.lock-current", "warning", "network", 6, "features", "Review the changed registry digest and refresh the Feature lock file if you accept it."),
    ("assets.mount-sources", "warning", "project", 6, "doctor", "Create the missing source path of the mount, or remove the mount from the definition."),
    ("audio.delegated", "info", "project", None, "audio", "Run the audio checks of the audio helper inside the workspace; doctor reads no audio device."),
]
_CONTAINER = [
    ("workspace.markers", "warning", "container", 6, "tmux-header", "Rebuild the workspace so that the Feature markers appear, then run doctor again."),
    ("workspace.refresh-pending", "warning", "container", 6, "tmux-header", "Run `aibox refresh` inside the workspace to render the managed files."),
    ("feature.installed", "warning", "container", 6, "tools", "Rebuild the workspace so that the selected Feature is installed."),
    ("diagnostics.resource-pressure", "warning", "container", 6, "doctor", "Stop the processes that use the named resource, or raise the threshold in customizations.aibox.diagnostics."),
]
_OPERATOR = [
    ("runtime.devcontainer-cli", "error", "host", 4, "lifecycle", "Install the pinned Dev Container CLI launcher that the operator policy names."),
    ("runtime.engine", "error", "host", 4, "lifecycle", "Start the container engine that the operator policy names, or correct the policy."),
    ("runtime.endpoint", "error", "host", 3, "authority", "Ask the operator to review the engine endpoint and update the policy fingerprint."),
    ("environment.state", "error", "host", 2, "lifecycle", "Inspect the environment and remove the duplicate; aibox acts on one exact environment only."),
    ("environment.drift", "warning", "host", 6, "lifecycle", "Rebuild the environment so that it matches the current definition."),
    ("operation.records", "warning", "host", 6, "lifecycle", "Inspect the interrupted operation and follow its recorded next action."),
    ("credential.source", "warning", "host", 6, "authority", "Create the missing credential source or fix its permissions; doctor never reads or validates the secret."),
]


def _harness_rows():
    rows = []
    for code, sev, text in HARNESS_STATIC:
        rows.append(("harness." + code, sev, "project", 6 if sev == "warning" else None, "harnesses", text + " See the harness guide for the exact edit."))
    for code, sev, text in HARNESS_PROBE:
        rows.append(("harness." + code, sev, "container", 6 if sev == "warning" else None, "harnesses", text + " See the harness guide for the exact edit."))
    return rows


ROWS = _CORE + _harness_rows() + _CONTAINER + _OPERATOR
SCOPES = {"project": ["local", "operator"], "process": ["local", "operator"], "container": ["local"],
          "network": ["local", "operator"], "host": ["operator"]}
# reasons: reason -> (status, template); {d} is the bounded subject
REASONS = {
    "project.definition": {"missing": ("failed", "The definition file {d} does not exist."), "unreadable": ("failed", "The definition file {d} cannot be read."),
                           "malformed": ("failed", "The definition file {d} is not valid JSON with comments."), "not_object": ("failed", "The definition file {d} does not hold one object.")},
    "project.build-inputs": {"missing_dockerfile": ("failed", "The Dockerfile {d} does not exist."), "missing_compose": ("failed", "The Compose file {d} does not exist."),
                             "missing_context": ("failed", "The build context {d} does not exist or leaves the project.")},
    "project.legacy-v0": {"present": ("failed", "The v0 file {d} is present and is not read by aibox v1.")},
    "settings.resolve": {r: ("failed", "The settings cannot be resolved: " + r + " at {d}.") for r in
                         ["malformed", "unreadable", "missing_selected_file", "not_regular_file", "duplicate_key", "unknown_key", "unsupported_version", "null_value",
                          "invalid_value", "unauthorized_source", "unknown_environment_name", "relative_env_file", "path_escape", "no_home", "usage_error"]},
    "settings.shadowed": {},
    "customization.schema": {"invalid": ("failed", "customizations.aibox does not match the schema at {d}.")},
    "feature.reference": {"invalid_reference": ("failed", "The Feature reference {d} is not valid."), "local_missing": ("failed", "The local Feature {d} does not exist."),
                          "local_escape": ("failed", "The local Feature {d} leaves the .devcontainer directory.")},
    "feature.manifest": {"manifest_missing": ("failed", "The local Feature {d} has no devcontainer-feature.json."), "manifest_invalid": ("failed", "The manifest of {d} is not valid."),
                         "id_mismatch": ("failed", "The id in the manifest of {d} differs from its directory name."), "default_outside_enum": ("failed", "An option default of {d} is outside its enum.")},
    "feature.options": {"unknown_option": ("failed", "The Feature {d} does not declare an option that the definition sets."), "wrong_type": ("failed", "An option of {d} has the wrong type."),
                        "value_outside_enum": ("failed", "An option of {d} is outside its enum.")},
    "feature.dependencies": {"invalid_reference": ("failed", "A dependsOn entry of {d} is not a valid reference."), "local_missing": ("failed", "A local dependency of {d} does not exist."),
                             "cycle": ("failed", "The local dependencies of {d} form a cycle.")},
    "feature.adaptation": {"catalog_enum_mismatch": ("failed", "The versions in lib/catalog.sh and in the manifest of {d} differ, or the manifest has no version enum."), "default_not_listed": ("failed", "The default version of {d} is not in its version list or differs from the default of lib/catalog.sh."),
                           "digest_missing": ("failed", "A version of {d} has no pinned digest for an architecture, or lib/catalog.sh names no target."), "digest_malformed": ("failed", "A pinned digest of {d} is not 64 hexadecimal digits or is the all-zero placeholder.")},
    "feature.ownership": {"generated_header": ("failed", "The copy {d} still carries a generated-file header.")},
    "feature.lock": {"lock_missing": ("failed", "There is no lock file for the registry Features."), "lock_malformed": ("failed", "The lock file {d} is not valid."),
                     "entry_missing": ("failed", "The lock file has no entry for {d}."), "entry_stale": ("failed", "The lock file has an entry for {d} that no Feature selects."),
                     "digest_mismatch": ("failed", "The lock entry of {d} differs from the pinned digest.")},
    "feature.lock-current": {"digest_changed": ("failed", "The registry digest of {d} differs from the lock file."), "registry_unreachable": ("unavailable", "The registry of {d} did not answer."),
                             "registry_auth_required": ("unavailable", "The registry of {d} needs authentication, which doctor never uses.")},
    "assets.mount-sources": {"source_missing": ("failed", "The mount source {d} does not exist.")},
    "audio.delegated": {"delegated": ("failed", "The audio Feature {d} is selected; audio checks belong to the audio helper.")},
    "workspace.markers": {"marker_missing": ("failed", "The marker of the Feature {d} is missing."), "marker_incompatible": ("failed", "The marker of the Feature {d} names an incompatible version.")},
    "workspace.refresh-pending": {"not_rendered": ("failed", "The managed files have not been rendered.")},
    "feature.installed": {"not_installed": ("failed", "The selected Feature {d} has no install marker.")},
    "diagnostics.resource-pressure": {"threshold_exceeded": ("failed", "A resource threshold is exceeded: {d}.")},
    "runtime.devcontainer-cli": {"missing": ("failed", "The Dev Container CLI launcher is missing."), "version_mismatch": ("failed", "The Dev Container CLI is not the pinned version.")},
    "runtime.engine": {"engine_unreachable": ("failed", "The container engine does not answer.")},
    "runtime.endpoint": {"fingerprint_changed": ("failed", "The engine endpoint differs from the policy fingerprint.")},
    "environment.state": {"ambiguous": ("failed", "More than one environment matches the project.")},
    "environment.drift": {"input_changed": ("failed", "The environment was built from other inputs than the current definition.")},
    "operation.records": {"interrupted": ("failed", "An interrupted operation {d} is recorded.")},
    "credential.source": {"missing": ("failed", "The credential source {d} does not exist."), "unreadable": ("failed", "The credential source {d} exists but this user cannot read it."),
                          "unknown": ("unavailable", "The credential source {d} cannot be seen from here.")},
}
for _c, _s, _n, _e, _t, _a in _harness_rows():
    REASONS[_c] = {"reported": ("failed", "The harness state reports " + _c.split(".", 1)[1] + ".")}
GENERIC = {
    "passed": "[ok] The check found no problem.",
    "skipped": {"not_applicable": "This check does not apply to the project.", "not_configured": "No threshold is configured.", "offline": "The online check is off.",
                "prerequisite_failed": "A prerequisite check failed.", "delegated": "The audio helper owns this check."},
    "unavailable": {"not_in_container": "The check needs the workspace container.", "probe_failed": "The probe failed.", "not_visible": "The host path is not visible from here.", "truncated": "More subjects failed than the result keeps."},
    "not_authorized": {"network_not_allowed": "The context does not allow network reads."},
}
SEVERITY = {r[0]: r[1] for r in ROWS}
NEEDS = {r[0]: r[2] for r in ROWS}
EXIT = {r[0]: r[3] for r in ROWS}
TOPIC = {r[0]: r[4] for r in ROWS}
ACTION = {r[0]: r[5] for r in ROWS}
CODES = [r[0] for r in ROWS]
EXIT_BY_REASON = {("settings.resolve", "unauthorized_source"): 3, ("project.definition", "missing"): 2}
RANK = {"status": ["failed", "not_authorized", "unavailable", "skipped", "passed"]}
SUBJECT_RE = re.compile(r"^[A-Za-z0-9._/:@~,-]{1,200}$")


def remediation(code):
    return f"{ACTION[code]} Read the guide aibox://guides/v1/{TOPIC[code]} for the steps."


def registry():
    out = []
    for code in CODES:
        needs = NEEDS[code]
        out.append({"code": code, "severity": SEVERITY[code], "scopes": SCOPES[needs], "needs": needs, "exit": EXIT[code], "guide": TOPIC[code],
                    "reasons": {r: {"status": s, "message": "[%s] %s" % (r, t)} for r, (s, t) in REASONS[code].items()}, "remediation": remediation(code)})
    return out


# ---------------------------------------------------------------- reading
def strip_jsonc(text):
    out, i, n, in_s, esc = [], 0, len(text), False, False
    while i < n:
        c = text[i]
        if in_s:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_s = False
            i += 1
        elif c == '"':
            in_s = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    s = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", s)


def load_jsonc(path):
    return json.loads(strip_jsonc(path.read_text()))


def subject(value):
    return value if SUBJECT_RE.match(value or "") else "<invalid>"


CONTROL_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
MAX_DEPTH = 10000


def safe_path(path):
    """DR-013: a path with a control or bidirectional character is replaced as a whole."""
    return "<invalid>" if CONTROL_RE.search(path) else path


def too_deep(text, limit=MAX_DEPTH):
    """limits.nestingDepth: the one depth check that precedes every JSONC parse."""
    depth = deepest = 0
    in_s = esc = False
    for c in text:
        if in_s:
            esc = (not esc and c == "\\")
            if c == '"' and not esc:
                in_s = False
        elif c == '"':
            in_s = True
        elif c in "[{":
            depth += 1
            deepest = max(deepest, depth)
        elif c in "]}":
            depth -= 1
    return deepest > limit


def finding(code, status, reason, d="", source="probe:fs", path=None):
    if status == "passed":
        msg = GENERIC["passed"]
    elif reason in REASONS.get(code, {}) and REASONS[code][reason][0] == status:
        msg = "[%s] %s" % (reason, REASONS[code][reason][1].format(d=subject(d)))
    else:
        msg = "[%s] %s" % (reason, GENERIC[status][reason])
    f = {"code": code, "severity": SEVERITY[code], "status": status, "message": msg, "source": source}
    if path:
        f["path"] = safe_path(path)
    f["observedAt"] = OBSERVED_AT
    f["remediation"] = remediation(code)
    return f


# ---------------------------------------------------------------- checks
class Run:
    def __init__(self, case, root):
        self.case, self.root = case, root
        self.facts = case.get("facts", {})
        self.ctx = case["context"]
        self.out = {}
        self.failed_codes = set()
        self.defn = None
        self.defn_path = ".devcontainer/devcontainer.json"
        self.cfg = (case.get("request", {}).get("config") or self.defn_path)

    def add(self, f):
        self.out.setdefault(f["code"], []).append(f)
        if f["status"] == "failed" and f["severity"] == "error":
            self.failed_codes.add(f["code"])

    def skip(self, code, reason):
        self.add(finding(code, "skipped", reason))

    def passed(self, code, source="probe:fs", path=None):
        self.add(finding(code, "passed", "ok", source=source, path=path))


def read_definition(r):
    p = r.root / r.cfg
    if not p.exists():
        r.add(finding("project.definition", "failed", "missing", r.cfg, "probe:fs", r.cfg))
    elif not p.is_file():
        r.add(finding("project.definition", "failed", "unreadable", r.cfg, "probe:fs", r.cfg))
    else:
        try:
            text = p.read_text()
            if too_deep(text):
                raise ValueError("nesting")
            d = json.loads(strip_jsonc(text))
        except (ValueError, UnicodeDecodeError):
            r.add(finding("project.definition", "failed", "malformed", r.cfg, "layer:project", r.cfg))
            return
        if not isinstance(d, dict):
            r.add(finding("project.definition", "failed", "not_object", r.cfg, "layer:project", r.cfg))
            return
        r.defn = d
        r.passed("project.definition", "layer:project", r.cfg)


def check_build_inputs(r):
    d, base = r.defn, (r.root / r.cfg).parent
    bad = []
    b = d.get("build") or {}
    b = b if isinstance(b, dict) else {}
    # DR-070: the members of the legacy top level, dockerFile and context, are examined like build.dockerfile and build.context
    for member, value, ptr in (("dockerfile", b.get("dockerfile"), ".build.dockerfile"), ("dockerfile", d.get("dockerFile"), ".dockerFile")):
        if isinstance(value, str) and not (base / value).is_file():
            bad.append(("missing_dockerfile", value, ptr))
    for value, ptr in ((b.get("context"), ".build.context"), (d.get("context"), ".context")):
        if isinstance(value, str):
            q = (base / value).resolve()
            inside = True
            try:
                q.relative_to(r.root.resolve())
            except ValueError:
                inside = False
            if not q.is_dir() or not inside:
                bad.append(("missing_context", value, ptr))
    dc = d.get("dockerComposeFile")
    for f in ([dc] if isinstance(dc, str) else dc or []):
        if not (base / f).is_file():
            bad.append(("missing_compose", f, ".dockerComposeFile"))
    if not bad:
        r.passed("project.build-inputs", "layer:project", r.cfg)
    for reason, d_, ptr in sorted(bad, key=lambda x: (x[2], x[1])):
        r.add(finding("project.build-inputs", "failed", reason, d_, "layer:project", r.cfg + "#" + ptr[1:]))


def check_legacy(r):
    found = [n for n in ("aibox.toml", ".aibox-home", ".root", ".aibox") if (r.root / n).exists()]
    if not found:
        r.passed("project.legacy-v0")
    for n in found:
        r.add(finding("project.legacy-v0", "failed", "present", n, "probe:fs", n))


def src_path(layer, source):
    """Project-layer sources are written relative to the project root; every other source as settings-and-logging@v1 gives it."""
    if layer == "project" and source.startswith("<PROJECT>/"):
        return source[len("<PROJECT>/"):]
    return source


def check_settings(r):
    s = r.facts.get("settings", {"effectiveConfig": [], "failure": None})
    fail = s.get("failure")
    if fail:
        reason = fail["reason"]
        layer = fail["layer"]
        r.add(finding("settings.resolve", "failed", reason, fail["key"], "layer:" + layer, fail["source"] + "#" + fail["key"]))
        r.skip("settings.shadowed", "prerequisite_failed")
        return
    r.passed("settings.resolve", "layer:built_in")
    rows = [e for e in s["effectiveConfig"] if e.get("overridden")]
    if not rows:
        r.passed("settings.shadowed", "layer:built_in")
    for e in sorted(rows, key=lambda e: e["key"]):
        f = finding("settings.shadowed", "passed", "ok", e["key"], "layer:" + e["layer"], src_path(e["layer"], e["source"]) + "#" + e["key"])
        f["message"] += " Key: %s. Winner: %s; shadowed: %s." % (subject(e["key"]), e["layer"], ", ".join(o["layer"] for o in e["overridden"]))
        r.add(f)


def customization(r):
    return ((r.defn.get("customizations") or {}).get("aibox")) if r.defn else None


def check_customization(r):
    from jsonschema import Draft202012Validator
    c = customization(r)
    if c is None:
        r.skip("customization.schema", "not_applicable")
        return
    schema = json.loads((REPO / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").read_text())
    errs = sorted(Draft202012Validator(schema).iter_errors(c), key=lambda e: [str(p) for p in e.absolute_path])
    if not errs:
        r.passed("customization.schema", "layer:project", r.cfg)
        return
    e = errs[0]
    ptr = "customizations.aibox" + "".join("." + str(p) for p in e.absolute_path if not isinstance(p, int))
    r.add(finding("customization.schema", "failed", "invalid", ptr, "layer:project", r.cfg + "#" + ptr))


def feature_refs(r):
    f = r.defn.get("features") or {}
    return sorted(f.items()) if isinstance(f, dict) else []


OCI = re.compile(r"^[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._-]+)+(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})?$")


def local_dir(r, ref):
    base = (r.root / r.cfg).parent
    p = (base / ref).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        return None
    return p


def dotted(ref):
    """DR-072: a reference with a `.` or `..` path segment is not valid."""
    return any(seg in (".", "..") for seg in ref.split("@")[0].split(":")[0].split("/"))


def check_references(r):
    bad = []
    for ref, _ in feature_refs(r):
        if ref.startswith("./") or ref.startswith("../"):
            p = local_dir(r, ref)
            if p is None:
                bad.append(("local_escape", ref))
            elif not p.is_dir():
                bad.append(("local_missing", ref))
        elif not OCI.match(ref) or dotted(ref):
            bad.append(("invalid_reference", ref))
    if not bad:
        r.passed("feature.reference", "layer:project", r.cfg)
    for reason, ref in sorted(bad, key=lambda x: x[1]):
        r.add(finding("feature.reference", "failed", reason, ref, "layer:project", r.cfg + "#features"))


def local_features(r):
    out = []
    for ref, opts in feature_refs(r):
        if ref.startswith("./"):
            p = local_dir(r, ref)
            if p is not None and p.is_dir():
                out.append((ref, p, opts))
    return out


def manifest_of(p):
    m = p / "devcontainer-feature.json"
    if not m.is_file():
        return None, "manifest_missing"
    try:
        text = m.read_text()
        if too_deep(text):
            return None, "manifest_invalid"
        d = json.loads(strip_jsonc(text))
    except ValueError:
        return None, "manifest_invalid"
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not isinstance(d.get("version"), str) or not isinstance(d.get("options", {}), dict):
        return None, "manifest_invalid"
    return d, None


def check_manifests(r):
    lf = local_features(r)
    if not lf:
        r.skip("feature.manifest", "not_applicable")
        return
    bad = []
    for ref, p, _ in lf:
        d, why = manifest_of(p)
        if why:
            bad.append((why, ref))
            continue
        if d["id"] != p.name:
            bad.append(("id_mismatch", ref))
            continue
        for name, o in sorted(d.get("options", {}).items()):
            if isinstance(o, dict) and "enum" in o and "default" in o and o["default"] not in o["enum"]:
                bad.append(("default_outside_enum", ref))
                break
    if not bad:
        r.passed("feature.manifest", "layer:project", r.cfg)
    for reason, ref in sorted(bad, key=lambda x: x[1]):
        r.add(finding("feature.manifest", "failed", reason, ref, "layer:project", r.cfg + "#features"))


def declared_options(r, ref, p):
    if p is not None:
        d, why = manifest_of(p)
        return None if why else d.get("options", {})
    for fid, f in OWNED.items():
        if ref.split("@")[0].split(":")[0] == OWNED_REGISTRY + "/" + fid:
            return f["options"]
    return None


def check_options(r):
    refs = feature_refs(r)
    bad, checked = [], 0
    for ref, opts in refs:
        p = local_dir(r, ref) if ref.startswith("./") else None
        if ref.startswith("./") and (p is None or not p.is_dir()):
            continue
        decl = declared_options(r, ref, p)
        if decl is None or not isinstance(opts, dict):
            continue
        checked += 1
        for k, v in sorted(opts.items()):
            if k not in decl:
                bad.append(("unknown_option", ref))
                break
            o = decl[k]
            t = o.get("type")
            ok_t = (t == "string" and isinstance(v, str)) or (t == "boolean" and isinstance(v, bool)) or t not in ("string", "boolean")
            if not ok_t:
                bad.append(("wrong_type", ref))
                break
            if "enum" in o and v not in o["enum"]:
                bad.append(("value_outside_enum", ref))
                break
    if not checked:
        r.skip("feature.options", "not_applicable")
        return
    if not bad:
        r.passed("feature.options", "layer:project", r.cfg)
    for reason, ref in bad:
        r.add(finding("feature.options", "failed", reason, ref, "layer:project", r.cfg + "#features"))


def check_dependencies(r):
    lf = local_features(r)
    if not lf:
        r.skip("feature.dependencies", "not_applicable")
        return
    graph, bad, unexamined = {}, [], 0
    for ref, p, _ in lf:
        d, why = manifest_of(p)
        if why:
            unexamined += 1
            continue
        deps = d.get("dependsOn") or {}
        graph[ref] = []
        for dep in sorted(deps):
            if dep.startswith("./"):
                q = local_dir(r, dep)
                if q is None or not q.is_dir():
                    bad.append(("local_missing", ref))
                else:
                    graph[ref].append(dep)
            elif not OCI.match(dep) or dotted(dep):
                bad.append(("invalid_reference", ref))

    # DR-044: a three-colour depth-first search visits each Feature once; a Feature is reported where it reaches a cycle
    state, reaches = {}, {}

    def visit(n):
        stack = [(n, iter(graph.get(n, [])))]
        state[n] = 1
        reaches[n] = False
        while stack:
            node, it = stack[-1]
            for m in it:
                if state.get(m) == 1:
                    reaches[node] = True
                elif m not in state:
                    state[m] = 1
                    reaches[m] = False
                    stack.append((m, iter(graph.get(m, []))))
                    break
                elif reaches[m]:
                    reaches[node] = True
            else:
                state[node] = 2
                stack.pop()
                if stack and reaches[node]:
                    reaches[stack[-1][0]] = True
    for n in sorted(graph):
        if n not in state:
            visit(n)
    for n in sorted(graph):
        if reaches.get(n):
            bad.append(("cycle", n))
    if not bad and unexamined:
        r.skip("feature.dependencies", "prerequisite_failed")
        return
    if not bad:
        r.passed("feature.dependencies", "layer:project", r.cfg)
    for reason, ref in sorted(set(bad), key=lambda x: (x[1], x[0])):
        r.add(finding("feature.dependencies", "failed", reason, ref, "layer:project", r.cfg + "#features"))


def catalog_vars(p):
    cs = p / "lib/catalog.sh"
    if not cs.is_file():
        return None
    vals = dict(re.findall(r"^(AIBOX_FEATURE_[A-Z_]+)='([^']*)'$", cs.read_text(), re.M))
    return vals


def check_adaptation(r):
    lf = [x for x in local_features(r) if (x[1] / "lib/catalog.sh").is_file()]
    if not lf:
        r.skip("feature.adaptation", "not_applicable")
        r.skip("feature.ownership", "not_applicable")
        return
    bad, own, unexamined = [], [], 0
    for ref, p, _ in lf:
        d, why = manifest_of(p)
        v = catalog_vars(p)
        if why or v is None:
            unexamined += 1
            continue
        versions = v.get("AIBOX_FEATURE_VERSIONS", "").split()
        vopt = (d.get("options", {}).get("version") or {})
        enum = vopt.get("enum")
        # DR-073: the manifest holds the option `version` with an enum equal to the versions of lib/catalog.sh
        if enum is None or sorted(enum) != sorted(versions):
            bad.append(("catalog_enum_mismatch", ref))
            continue
        default = v.get("AIBOX_FEATURE_DEFAULT_VERSION")
        if default not in versions or ("default" in vopt and vopt["default"] != default):
            bad.append(("default_not_listed", ref))
            continue
        archs = sorted({t.split(":")[3] for t in v.get("AIBOX_FEATURE_TARGETS", "").split() if t.count(":") >= 4})
        inst = (p / "install.sh").read_text() if (p / "install.sh").is_file() else ""
        pinned = dict(((a, b), c) for a, b, c in re.findall(r"^\s*([0-9][0-9A-Za-z.+-]*)/(amd64|arm64)\) sha256=(\S+?)\s*;;", inst, re.M))
        problem = None if archs else "digest_missing"
        for ver in versions:
            for a in archs:
                if (ver, a) not in pinned:
                    problem = problem or "digest_missing"
                elif not re.fullmatch(r"[0-9a-f]{64}", pinned[(ver, a)]) or set(pinned[(ver, a)]) == {"0"}:
                    problem = "digest_malformed"
        if problem:
            bad.append((problem, ref))
        if (p / "lib/catalog.sh").read_text().startswith("# Generated by") and "do not edit" in (p / "lib/catalog.sh").read_text().split("\n")[0]:
            own.append(ref)
    if not bad and unexamined:
        r.skip("feature.adaptation", "prerequisite_failed")
    elif not bad:
        r.passed("feature.adaptation", "layer:project", r.cfg)
    for reason, ref in sorted(bad, key=lambda x: x[1]):
        r.add(finding("feature.adaptation", "failed", reason, ref, "layer:project", r.cfg + "#features"))
    if not own and unexamined:
        r.skip("feature.ownership", "prerequisite_failed")
    elif not own:
        r.passed("feature.ownership", "layer:project", r.cfg)
    for ref in sorted(own):
        r.add(finding("feature.ownership", "failed", "generated_header", ref, "layer:project", r.cfg + "#features"))


def check_lock(r):
    refs = [ref for ref, _ in feature_refs(r) if not ref.startswith(".") and OCI.match(ref)]
    if not refs:
        r.skip("feature.lock", "not_applicable")
        return
    lock = (r.root / r.cfg).parent / "devcontainer-lock.json"
    if not lock.is_file():
        r.add(finding("feature.lock", "failed", "lock_missing", "", "probe:lock", ".devcontainer/devcontainer-lock.json"))
        return
    try:
        text = lock.read_text()
        assert not too_deep(text)
        entries = json.loads(strip_jsonc(text))["features"]
        assert isinstance(entries, dict)
        # DR-074: every entry holds `resolved` as <reference>@sha256:<64 hexadecimal digits>
        assert all(isinstance(e, dict) and re.search(r"@sha256:[0-9a-f]{64}$", str(e.get("resolved", ""))) for e in entries.values())
    except (ValueError, KeyError, AssertionError):
        r.add(finding("feature.lock", "failed", "lock_malformed", ".devcontainer/devcontainer-lock.json", "probe:lock", ".devcontainer/devcontainer-lock.json"))
        return
    bad = []
    for ref in refs:
        if ref not in entries:
            bad.append(("entry_missing", ref))
        elif "@sha256:" in ref and not str(entries[ref].get("resolved", "")).endswith(ref.split("@")[1]):
            bad.append(("digest_mismatch", ref))
    for k in sorted(entries):
        if k not in refs:
            bad.append(("entry_stale", k))
    if not bad:
        r.passed("feature.lock", "probe:lock", ".devcontainer/devcontainer-lock.json")
    for reason, ref in sorted(bad, key=lambda x: (x[1], x[0])):
        r.add(finding("feature.lock", "failed", reason, ref, "probe:lock", ".devcontainer/devcontainer-lock.json"))


REGISTRY_STATES = {
    "changed": ("failed", "digest_changed"), "token_changed": ("failed", "digest_changed"),
    "unreachable": ("unavailable", "registry_unreachable"), "token_huge": ("unavailable", "registry_unreachable"), "token_endless": ("unavailable", "registry_unreachable"),
    "garbage": ("unavailable", "registry_unreachable"), "redirect_userinfo": ("unavailable", "registry_unreachable"),
    "auth_required": ("unavailable", "registry_auth_required"), "foreign_realm": ("unavailable", "registry_auth_required"), "http_realm": ("unavailable", "registry_auth_required"),
    "second_401": ("unavailable", "registry_auth_required"),
}


def lock_entries(r):
    """The usable entries of the lock file by reference, or None where the lock is missing or malformed (the findings of feature.lock)."""
    lock = (r.root / r.cfg).parent / "devcontainer-lock.json"
    try:
        text = lock.read_text()
        assert not too_deep(text)
        entries = json.loads(strip_jsonc(text))["features"]
        assert isinstance(entries, dict) and all(isinstance(e, dict) and re.search(r"@sha256:[0-9a-f]{64}$", str(e.get("resolved", ""))) for e in entries.values())
    except (OSError, ValueError, KeyError, AssertionError):
        return None
    return entries


def check_lock_current(r):
    if r.case.get("request", {}).get("offline", True):
        r.skip("feature.lock-current", "offline")
        return
    if r.ctx == "local":
        r.add(finding("feature.lock-current", "not_authorized", "network_not_allowed"))
        return
    # DR-074: a reference is compared only where the lock file has a usable entry for it and it names a tag or a digest;
    # where nothing was compared the finding is skipped, never passed
    states = {ref: "changed" for ref in r.facts.get("registryChanged", [])}
    states.update(r.facts.get("registry", {}))
    entries = lock_entries(r) if r.defn is not None else None
    out, compared = [], 0
    refs = [ref for ref, _ in feature_refs(r) if not ref.startswith(".") and OCI.match(ref) and not dotted(ref)] if r.defn is not None else []
    for ref in sorted(set(refs) | set(states)):
        if ref in refs and not re.search(r"(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})$", ref.rsplit("/", 1)[-1]):
            out.append(finding("feature.lock-current", "skipped", "not_applicable", ref, "probe:registry", ".devcontainer/devcontainer-lock.json"))
        elif ref in refs and (entries is None or ref not in entries):
            out.append(finding("feature.lock-current", "skipped", "prerequisite_failed", ref, "probe:registry", ".devcontainer/devcontainer-lock.json"))
        elif ref in states and states[ref] not in ("same", "token_same"):
            status, reason = REGISTRY_STATES[states[ref]]
            out.append(finding("feature.lock-current", status, reason, ref, "probe:registry", ".devcontainer/devcontainer-lock.json"))
        elif ref in states:
            compared += 1
    if not out:
        r.passed("feature.lock-current", "probe:registry")
    for f in out:
        r.add(f)


def check_mounts(r):
    mounts = r.defn.get("mounts") or []
    bad = []
    for m in mounts if isinstance(mounts, list) else []:
        s = m if isinstance(m, str) else "type=%s,source=%s,target=%s" % (m.get("type"), m.get("source"), m.get("target"))
        kv = dict(kv.split("=", 1) for kv in s.split(",") if "=" in kv)
        src = kv.get("source", kv.get("src", ""))
        if src.startswith("${localWorkspaceFolder}/"):
            rel = src[len("${localWorkspaceFolder}/"):]
            # a dangling link is missing: exists() follows links
            if not (r.root / rel).exists():
                bad.append(rel)
    if not bad:
        r.passed("assets.mount-sources", "layer:project", r.cfg)
    for rel in sorted(bad):
        r.add(finding("assets.mount-sources", "failed", "source_missing", rel, "layer:project", r.cfg + "#mounts"))


def check_audio(r):
    sel = sorted(ref for ref, _ in feature_refs(r) if re.search(r"/audio(/|:|@|$)", ref))
    if not sel:
        r.skip("audio.delegated", "not_applicable")
    for ref in sel:
        r.add(finding("audio.delegated", "skipped", "delegated", ref, "layer:project", r.cfg + "#features"))


def check_harness(r):
    hf = r.facts.get("harnessFindings")
    probe_codes = {"harness." + c for c, _, _ in HARNESS_PROBE}
    for code, sev, _ in HARNESS_STATIC + HARNESS_PROBE:
        full = "harness." + code
        if full in probe_codes and r.ctx != "local":
            continue
        if full in probe_codes and not r.facts.get("inContainer"):
            r.add(finding(full, "unavailable", "not_in_container"))
            continue
        if hf is None:
            r.skip(full, "not_applicable")
        elif code in hf:
            r.add(finding(full, "failed", "reported", "", "layer:project", r.cfg + "#customizations.aibox.harnesses"))
        else:
            r.passed(full, "layer:project", r.cfg)


def needs_container(r, code):
    if not r.facts.get("inContainer"):
        r.add(finding(code, "unavailable", "not_in_container"))
        return False
    return True


def check_container(r):
    c = "workspace.markers"
    if needs_container(r, c):
        want = sorted(n for n in ("terminal", "theme", "preview") if any(ref.endswith("workspace/" + n) or ("/workspace/" + n + ":") in ref or ("/workspace/" + n + "@") in ref for ref, _ in feature_refs(r)))
        if not want:
            r.skip(c, "not_applicable")
        else:
            m = r.facts.get("markers", {})
            bad = [(("marker_missing" if m.get(n) is None else "marker_incompatible"), n) for n in want if m.get(n) is None or not m[n].get("compatible", True)]
            if not bad:
                r.passed(c, "probe:marker")
            for reason, n in bad:
                r.add(finding(c, "failed", reason, n, "probe:marker"))
    c = "workspace.refresh-pending"
    if needs_container(r, c):
        if r.facts.get("markers", {}).get("terminal") is None:
            r.skip(c, "not_applicable")
        elif r.facts.get("generationCurrent"):
            r.passed(c, "probe:marker")
        else:
            r.add(finding(c, "failed", "not_rendered", "", "probe:marker"))
    c = "feature.installed"
    if needs_container(r, c):
        sel = sorted(i for i in r.facts.get("selectedFeatureIds", []))
        inst = set(r.facts.get("installedFeatures", []))
        # DR-077: only the Features with a record (selectedFeatureIds), and only in the container of the project (ownContainer)
        if not r.facts.get("ownContainer", True) or not sel:
            r.skip(c, "not_applicable")
        else:
            miss = [s for s in sel if s not in inst]
            if not miss:
                r.passed(c, "probe:marker")
            for s in miss:
                r.add(finding(c, "failed", "not_installed", s, "probe:marker"))
    c = "diagnostics.resource-pressure"
    if needs_container(r, c):
        cust = customization(r) or {}
        th = cust.get("diagnostics", {})
        use = {"memory_mib_warn": "memoryMiB", "oom_kill_warn": "oomKills", "process_count_warn": "processes"}
        active = {k: v for k, v in th.items() if k in use and v > 0}
        cg = r.facts.get("cgroup")
        if not active:
            r.skip(c, "not_configured")
        elif cg is None or any(cg.get(use[k]) is None for k in active):
            # a metric that cannot be read is unavailable, never zero
            r.add(finding(c, "unavailable", "probe_failed"))
        else:
            over = sorted(k for k, v in active.items() if cg[use[k]] >= v)
            if not over:
                r.passed(c, "layer:project", r.cfg)
            else:
                r.add(finding(c, "failed", "threshold_exceeded", ",".join(over), "layer:project", r.cfg + "#customizations.aibox.diagnostics." + over[0]))


def check_operator(r):
    op = r.facts.get("operator", {})
    cli = op.get("devcontainerCli")
    if cli == "missing":
        r.add(finding("runtime.devcontainer-cli", "failed", "missing", "", "probe:engine"))
    elif cli == "other":
        r.add(finding("runtime.devcontainer-cli", "failed", "version_mismatch", "", "probe:engine"))
    elif cli == "crashed":
        # DR-078: a launcher that exits with an error or hangs says nothing about its version
        r.add(finding("runtime.devcontainer-cli", "unavailable", "probe_failed", "", "probe:engine"))
    else:
        r.passed("runtime.devcontainer-cli", "probe:engine")
    engine_down = op.get("engine") == "down"
    endpoint = op.get("endpoint")
    if engine_down:
        r.add(finding("runtime.engine", "failed", "engine_unreachable", "", "probe:engine"))
        r.skip("runtime.endpoint", "prerequisite_failed")
    else:
        r.passed("runtime.engine", "probe:engine")
        if endpoint == "changed":
            r.add(finding("runtime.endpoint", "failed", "fingerprint_changed", "", "probe:engine"))
        elif endpoint == "unreadable":
            # the engine answered but its endpoint could not be read: not a change of the endpoint
            r.add(finding("runtime.endpoint", "unavailable", "probe_failed", "", "probe:engine"))
        else:
            r.passed("runtime.endpoint", "probe:engine")
    envs = op.get("environments", 1)
    if engine_down or endpoint in ("changed", "unreadable") or r.defn is None:
        # DR-025: no environment can be found without an engine, a trusted endpoint and a loadable definition
        r.skip("environment.state", "prerequisite_failed")
        r.skip("environment.drift", "prerequisite_failed")
    elif envs == "unreadable":
        r.add(finding("environment.state", "unavailable", "probe_failed", "", "probe:engine"))
        r.skip("environment.drift", "prerequisite_failed")
    elif envs > 1:
        r.add(finding("environment.state", "failed", "ambiguous", "", "probe:engine"))
        r.skip("environment.drift", "prerequisite_failed")
    else:
        r.passed("environment.state", "probe:engine")
        if op.get("drift"):
            r.add(finding("environment.drift", "failed", "input_changed", "", "probe:engine"))
        elif envs == 1 and (op.get("creationRecord") is False or op.get("records") == "unreadable"):
            # without a readable record of the creation the inputs of the container are unknown
            r.add(finding("environment.drift", "unavailable", "probe_failed", "", "probe:engine"))
        else:
            r.passed("environment.drift", "probe:engine")
    recs = sorted(op.get("interrupted", []))
    if op.get("records") == "unreadable":
        r.add(finding("operation.records", "unavailable", "probe_failed", "", "probe:records"))
    else:
        if not recs:
            r.passed("operation.records", "probe:records")
        for rec in recs:
            r.add(finding("operation.records", "failed", "interrupted", rec, "probe:records"))
    cs = op.get("credentialSources", [])
    if not cs:
        r.skip("credential.source", "not_applicable")
    else:
        ok = True
        for s in sorted(cs, key=lambda s: s["path"]):
            st = s["state"]
            if st in ("present", "present_fifo"):
                continue
            ok = False
            r.add(finding("credential.source", {"missing": "failed", "unreadable": "failed", "unknown": "unavailable"}[st], st, s["path"], "probe:fs", s["path"]))
        if ok:
            r.passed("credential.source", "probe:fs")


def run(case, root):
    r = Run(case, root)
    ctx = r.ctx
    req = case.get("request", {})
    explicit = req.get("checks")
    read_definition(r)
    d_ok = r.defn is not None
    names = [x for x in CODES if ctx in SCOPES[NEEDS[x]]]
    if explicit:
        unknown = [c for c in explicit if c not in names]
        if unknown:
            return {"error": "invalid_input", "unknown": sorted(unknown)}
    proj_checks = [("project.build-inputs", check_build_inputs), ("project.legacy-v0", lambda r: check_legacy(r)),
                   ("customization.schema", check_customization), ("feature.reference", check_references), ("feature.manifest", check_manifests),
                   ("feature.options", check_options), ("feature.dependencies", check_dependencies), ("feature.adaptation", check_adaptation),
                   ("feature.lock", check_lock), ("assets.mount-sources", check_mounts), ("audio.delegated", check_audio)]
    if d_ok:
        for code, fn in proj_checks:
            fn(r)
        check_harness(r)
    else:
        for code in names:
            if code.startswith(("project.build", "customization", "feature.", "assets.", "audio.", "harness.")) and code not in ("feature.installed", "feature.lock-current"):
                if code.startswith("harness.") and code in {"harness." + c for c, _, _ in HARNESS_PROBE} and not r.facts.get("inContainer"):
                    r.add(finding(code, "unavailable", "not_in_container"))
                else:
                    r.skip(code, "prerequisite_failed")
        check_legacy(r)
    check_settings(r)
    check_lock_current(r)
    if ctx == "operator":
        check_operator(r)
    if ctx == "local":
        check_container(r)
    findings = []
    for code in names:
        findings.extend(r.out.get(code, []))
    if explicit:
        findings = [f for f in findings if f["code"] in explicit]
    findings.sort(key=lambda f: (CODES.index(f["code"]), f.get("path", ""), f["message"]))
    findings = cap_per_code(findings)
    complete = not any(f["status"] in ("unavailable", "not_authorized") for f in findings)
    return {"findings": findings, "complete": complete, "exit": exit_class(findings, complete, bool(explicit)), "outcome": "succeeded"}


PER_CODE_MAX = 16


def cap_per_code(findings):
    """At most 16 failed findings per code; the rest collapse into one unavailable finding of that code with reason truncated."""
    out, seen = [], {}
    for f in findings:
        if f["status"] == "failed":
            n = seen.get(f["code"], 0) + 1
            seen[f["code"]] = n
            if n > PER_CODE_MAX:
                continue
        out.append(f)
    for code, n in seen.items():
        if n > PER_CODE_MAX:
            i = max(k for k, f in enumerate(out) if f["code"] == code)
            out.insert(i + 1, finding(code, "unavailable", "truncated", "", "probe:fs"))
    return out


def exit_class(findings, complete, explicit):
    errs = []
    action = False
    for f in findings:
        if f["status"] != "failed":
            continue
        if f["severity"] == "error":
            reason = re.match(r"\[([a-z_]+)\]", f["message"]).group(1)
            errs.append(EXIT_BY_REASON.get((f["code"], reason), EXIT[f["code"]]))
        elif f["severity"] == "warning":
            action = True
    for k in (3, 2, 4, 5, 6):
        if k in errs:
            return k
    if action or (explicit and not complete):
        return 6
    return 0
