# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Validate the real JSON Schema vocabulary and regression fixtures offline after install."""
import copy
import json
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
import posixpath
from spec_paths import ENVIRONMENT_LIFECYCLE_V5, ENVIRONMENT_LIFECYCLE_V6, frozen_path, CREDENTIAL_TRANSFER, CREDENTIAL_TRANSFER_V2, CREDENTIAL_TRANSFER_V3, ENVIRONMENT_LIFECYCLE, ENVIRONMENT_LIFECYCLE_V3, ENVIRONMENT_LIFECYCLE_V4, OPERATION_CORE, OPERATION_CORE_V2, SETTINGS_AND_LOGGING, EXAMPLES, NATIVE_STARTERS, ROADMAP, ROADMAP_SCHEMA, TEMPLATES, TOOL_CATALOG, WORKSPACE_CUSTOMIZATION

schemas = {p.name: json.loads(p.read_text()) for p in [*OPERATION_CORE.glob("schemas/*.schema.json"), SETTINGS_AND_LOGGING / "schemas/log-event.schema.json", SETTINGS_AND_LOGGING / "schemas/process-settings.schema.json", *TOOL_CATALOG.glob("schemas/*.schema.json"), *WORKSPACE_CUSTOMIZATION.glob("schemas/*.schema.json"), ROADMAP_SCHEMA]}
CT_VERSIONS = {"v1": CREDENTIAL_TRANSFER, "v2": CREDENTIAL_TRANSFER_V2, "v3": CREDENTIAL_TRANSFER_V3}
for tag, root in CT_VERSIONS.items():
    schemas.update({f"credential-delivery.{tag}.schema.json": json.loads((root / "schemas/credential-delivery.schema.json").read_text()), f"credential-transfer-result.{tag}.schema.json": json.loads((root / "schemas/operation-result.schema.json").read_text())})
LC_NAMES = {"lc-result": "operation-result", "lc-record": "operation-record", "lc-scenario": "fake-scenario", "lc-evidence": "host-evidence", "lc-request": "operation-request", "lc-policy": "operator-policy"}
LC_VERSIONS = {"v2": ("lc", ENVIRONMENT_LIFECYCLE), "v3": ("lc3", ENVIRONMENT_LIFECYCLE_V3), "v4": ("lc4", ENVIRONMENT_LIFECYCLE_V4), "v5": ("lc5", ENVIRONMENT_LIFECYCLE_V5), "v6": ("lc6", ENVIRONMENT_LIFECYCLE_V6)}
for prefix, lc_root in LC_VERSIONS.values():
    for key, fname in LC_NAMES.items():
        schemas[f"{key.replace('lc', prefix, 1)}.schema.json"] = json.loads((lc_root / f"schemas/{fname}.schema.json").read_text())
for fname in ("attack-cases", "engine-states"):
    schemas[f"lc4-{fname}.schema.json"] = json.loads((ENVIRONMENT_LIFECYCLE_V4 / f"schemas/{fname}.schema.json").read_text())
registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in schemas.values())
validators = {}
for name, schema in schemas.items():
    Draft202012Validator.check_schema(schema)
    validators[name] = Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())

count = 0
def check(name, value, valid=True):
    global count
    errors = list(validators[name].iter_errors(value))
    assert bool(errors) != valid, (name, valid, [e.message for e in errors][:3], value)
    count += 1

d = "sha256:" + "0" * 64
t = "2026-09-26T12:00:00Z"
base = dict(schemaVersion="aibox.operation-request/v1", requestId="case-1", projectRoot="/workspace")
requests = {
    "build_environment": dict(expectedInputDigest=d, runtimeContext="test", frozenLockfile=True, noCache=True),
    "start_environment": dict(expectedInputDigest=d, runtimeContext="test"),
    "stop_environment": dict(expectedInputDigest=d, runtimeContext="test", resourceId="abc"),
    "remove_environment": dict(expectedInputDigest=d, runtimeContext="test", resourceId="abc", acknowledgeDisruption=True),
    "rebuild_environment": dict(expectedInputDigest=d, runtimeContext="test", resourceId="abc", acknowledgeDisruption=True),
    "inspect_environment": dict(runtimeContext="test", effectiveConfig=True),
    "check_environment": dict(offline=True),
    "inspect_workspace": dict(effectiveConfig=True),
    "check_workspace": dict(offline=True),
    "refresh_workspace": dict(expectedInputDigest=d, scope="theme", theme="gruvbox", mode="dark"),
    "read_logs": dict(source="session", tailLines=100, since=t),
    "inspect_operation": dict(operationId="prior-1"),
    "migrate_preview": dict(sourceRoot="/old", destinationRoot="/new"),
    "migrate_apply": dict(planId="plan-1", expectedInputDigest=d),
    "migrate_rollback": dict(planId="plan-1", expectedInputDigest=d),
}
for operation, fields in requests.items():
    req = dict(base, operation=operation, **fields)
    check("operation-request.schema.json", req)
    check("operation-request.schema.json", dict(req, arbitraryShell="unsafe"), False)
    if operation.endswith("_workspace"):
        check("operation-request.schema.json", dict(req, runtimeContext="host"), False)
check("operation-request.schema.json", dict(base, operation="inspect_environment", runtimeContext="test", acknowledgeDisruption=True), False)
check("operation-request.schema.json", dict(base, operation="read_logs", source="runtime", tailLines=1001), False)
check("operation-request.schema.json", dict(base, operation="read_logs", source="session", tailLines=1, since="yesterday"), False)
check("operation-request.schema.json", dict(base, operation="rebuild_environment", **dict(requests["rebuild_environment"], acknowledgeDisruption=False)), False)
check("operation-request.schema.json", dict(base, operation="start_environment", runtimeContext="test"), False)
check("operation-request.schema.json", dict(base, operation="read_logs", source="runtime", tailLines=10), False)
check("operation-request.schema.json", dict(base, operation="read_logs", source="runtime", tailLines=10, runtimeContext="test", resourceId="abc"))

envelope = dict(schemaVersion="aibox.operation-result/v1", requestId="case-1", actors=dict(initiator="user", executor="operator"), outcome="succeeded", target=dict(scope="operator", workspaceRoot="/workspace"), inputDigest=d, changedResources=[], warnings=[], evidence=[])
inspection = dict(state="absent", resources=[], configuration=[], observedAt=t)
payloads = {op: dict(resources=[], retainedData=[]) for op in ["start_environment", "stop_environment", "remove_environment", "rebuild_environment"]}
payloads.update(build_environment=dict(images=[]), inspect_environment=inspection, inspect_workspace=inspection,
    check_environment=dict(findings=[], complete=True), check_workspace=dict(findings=[], complete=True),
    read_logs=dict(source="session", entries=[dict(text="redacted")], truncated=False),
    refresh_workspace=dict(changedFiles=[], rebuildRequired=False, sessionRestartRequired=False),
    inspect_operation=dict(operationId="prior-1", originalOperation="start_environment", state="partial", lastConfirmedStep="created", completedEffects=[], unknownEffects=[], nextAction="inspect_environment"))
for op in ["migrate_preview", "migrate_apply", "migrate_rollback"]:
    payloads[op] = dict(planId="plan-1", manifest="state:plan-1", conflicts=[], activated=False)
for operation, data in payloads.items():
    result = dict(envelope, operation=operation, data=data)
    check("operation-result.schema.json", result)
    bad = copy.deepcopy(result)
    bad["data"]["secret"] = "unexpected"
    check("operation-result.schema.json", bad, False)
# First build and malformed requests have no discovered container or input hash.
early = {k: v for k, v in envelope.items() if k not in ["target", "inputDigest"]}
error = dict(code="invalid_input", category="invalid_input", message="Invalid source", retryable=False, nextAction="edit_configuration")
check("operation-result.schema.json", dict(early, operation="invalid_request", outcome="failed", error=error))
check("operation-result.schema.json", dict(early, operation="build_environment", outcome="refused", error=dict(error, category="denied")))
check("operation-result.schema.json", dict(early, operation="build_environment", outcome="timed_out", error=dict(error, category="timeout")))
check("operation-result.schema.json", dict(early, operation="start_environment", outcome="partial", error=error), False)
check("operation-result.schema.json", dict(envelope, operation="read_logs"), False)
check("operation-result.schema.json", dict(envelope, operation="read_logs", data=payloads["read_logs"], error=error), False)
policy = dict(schemaVersion="aibox.operator-policy/v1", principal="operator", allowedRoots=["/workspace"], executables=dict(devcontainer="/usr/bin/devcontainer", runtime="/usr/bin/docker"), runtimeContexts=[dict(name="test", kind="docker", endpointFingerprint=d)], operations=["start_environment"], grants=[])
check("operator-policy.schema.json", policy)
check("operator-policy.schema.json", dict(policy, allowEverything=True), False)
check("operator-policy.schema.json", dict(policy, allowedRoots=["relative"]), False)
operation_record = dict(schemaVersion="aibox.operation-record/v1", operationId="case-1", requestFingerprint=d, operation="start_environment", projectRoot="/workspace", inputDigest=d, createdAt=t, updatedAt=t, executor="operator", state="executing", lastConfirmedStep="authorized", resources=[], completedEffects=[], unknownEffects=[])
check("operation-record.schema.json", operation_record)
check("operation-record.schema.json", dict(operation_record, result=dict(envelope, operation="start_environment", data=payloads["start_environment"])))
check("operation-record.schema.json", dict(operation_record, createdAt="not-a-date"), False)
roadmap = json.loads(ROADMAP.read_text())
check("roadmap.schema.json", roadmap)
missing_demo = copy.deepcopy(roadmap)
missing_demo.pop("demos")
check("roadmap.schema.json", missing_demo, False)
invalid_demo = copy.deepcopy(roadmap)
invalid_demo["demos"]["V1-03"]["run"] = ""
check("roadmap.schema.json", invalid_demo, False)
missing_completion_commit = copy.deepcopy(roadmap)
missing_completion_commit["groups"][0]["items"][2].pop("implementationCommit")
check("roadmap.schema.json", missing_completion_commit, False)
missing_completion_evidence = copy.deepcopy(roadmap)
missing_completion_evidence["groups"][0]["items"][2].pop("evidence")
check("roadmap.schema.json", missing_completion_evidence, False)
released_without_release = copy.deepcopy(roadmap)
released_without_release["groups"][0]["items"][2]["status"] = "released"
check("roadmap.schema.json", released_without_release, False)
former_status = copy.deepcopy(roadmap)
former_status["groups"][0]["items"][2]["status"] = "shipped"
check("roadmap.schema.json", former_status, False)
released_done = copy.deepcopy(released_without_release)
released_done["groups"][0]["items"][2]["release"] = "v1.0.0-alpha.1"
check("roadmap.schema.json", released_done)
missing_completion_note = copy.deepcopy(roadmap)
missing_completion_note["groups"][0]["items"][2].pop("devNote")
check("roadmap.schema.json", missing_completion_note, False)
legacy_completion = copy.deepcopy(roadmap)
legacy_completion["groups"][0]["items"][2]["implementationStatus"] = "done"
check("roadmap.schema.json", legacy_completion, False)
check("customization.schema.json", dict(schemaVersion="1", latex=dict(preview=dict(document="overview"))))
native_features = json.loads((TOOL_CATALOG / "fixtures/v1-05-native-features.json").read_text())
assert native_features["schemaVersion"] == "aibox.v1-05-native-features/v1"
assert len(native_features["selected"]) == 1
for example_name in ("minimal", "customized"):
    example_path = EXAMPLES / example_name / ".devcontainer" / "devcontainer.json"
    # The maintained files are JSONC option catalogs: whole-line comments
    # describe inactive choices and must not become active configuration.
    active_lines = (line for line in example_path.read_text().splitlines()
                    if not line.lstrip().startswith("//"))
    example = json.loads("\n".join(active_lines))
    if example_name == "minimal":
        assert "features" not in example, "minimal: optional Feature selected"
    else:
        # V1-11 adds the workspace Features that the demo `aibox refresh --project examples/customized` needs.
        features = example.get("features", {})
        assert all(features.get(key) == value for key, value in native_features["selected"].items()), "customized: native Feature selection drift"
        extra = set(features) - set(native_features["selected"])
        assert all(("aibox-features/workspace/runtime:" in k or "aibox-features/workspace/terminal:" in k or "aibox-features/workspace/theme:" in k
                    # workspace-review@v1 RV-095: the example also selects workspace/review, git-ui/lazygit and git-ui/gh.
                    or "aibox-features/workspace/review:" in k or "aibox-features/git-ui/lazygit:" in k or k.startswith("ghcr.io/devcontainers/features/github-cli@sha256:") or "aibox-features/workspace/sidebar:" in k) for k in extra), "customized: unexpected extra Feature"
    assert "aibox" not in example, f"{example_name}: misplaced aibox configuration"
    extension = example.get("customizations", {}).get("aibox")
    if example_name == "minimal":
        assert extension is None, "minimal: customization must remain optional"
    else:
        assert extension is not None, "customized: missing aibox customization"
        check("customization.schema.json", extension)
check("customization.schema.json", dict(schemaVersion="2"), False)
check("customization.schema.json", dict(schemaVersion="1", workspace=dict(theme=None)), False)
for key, value in {"enabled": True, "port": 8765, "bind": "0.0.0.0", "allow_public": True, "engine": "native"}.items():
    check("customization.schema.json", dict(schemaVersion="1", latex=dict(preview={key: value})), False)
settings = dict(schemaVersion="1", output=dict(format="json", color="never"), logging=dict(level="info", format="jsonl", rotationMiB=10, retentionFiles=7, retentionDays=7), execution=dict(timeoutSeconds=300))
check("process-settings.schema.json", settings)
check("process-settings.schema.json", dict(settings, operatorPolicy="/unsafe"), False)
check("process-settings.schema.json", dict(settings, logging=dict(level="verbose")), False)
event = dict(schemaVersion="aibox.log-event/v1", timestamp=t, severity="info", event="operation.started", component="app", requestId="case-1", sequence=0, fields=dict(scope="operator"))
check("log-event.schema.json", event)
check("log-event.schema.json", dict(event, secret="unexpected"), False)
check("log-event.schema.json", dict(event, sequence=-1), False)

# operation-core@v1 interfaces.json must describe the schemas it indexes.
core = json.loads((OPERATION_CORE / "interfaces.json").read_text())
core_request, core_result, core_record = (schemas[name] for name in ["operation-request.schema.json", "operation-result.schema.json", "operation-record.schema.json"])
core_error = core_result["properties"]["error"]["properties"]
assert core["operations"] == [branch["properties"]["operation"]["const"] for branch in core_request["oneOf"]]
assert core["operations"] + ["invalid_request"] == core_result["properties"]["operation"]["enum"]
assert core["operations"] == core_record["properties"]["operation"]["enum"]
assert core["outcomes"] == core_result["properties"]["outcome"]["enum"]
assert core["errors"]["categories"] == core_error["category"]["enum"] and core["errors"]["nextActions"] == core_error["nextAction"]["enum"]
assert core["ids"]["pattern"] == core_result["properties"]["requestId"]["pattern"] and core["ids"]["digest"] == core_result["properties"]["inputDigest"]["pattern"]
assert core["record"]["states"] == core_record["properties"]["state"]["enum"] and core["record"]["required"] == core_record["required"]
for branch in core_request["oneOf"]:
    name = branch["properties"]["operation"]["const"]
    members = [key for key in branch["properties"] if key not in ("schemaVersion", "operation", "requestId", "projectRoot")]
    required = [key for key in branch["required"] if key in members]
    assert core["requests"][name] == {"required": required, "optional": [key for key in members if key not in required]}, name
for name, entry in core["schemas"].items():
    if "path" in entry:
        indexed = json.loads((OPERATION_CORE / entry["path"]).read_text())
        assert indexed["$id"].endswith("/spec/operation-core/v1/" + entry["path"]), name
        version = indexed["oneOf"][0]["properties"] if "oneOf" in indexed else indexed["properties"]
        assert version["schemaVersion"] == {"const": entry["schemaVersion"]}, name

# operation-core@v2: the schemas of version 1 under new IDs, and the cases of OPC-082 and OPC-083.
for path_ in sorted(OPERATION_CORE.glob("schemas/*.json")):
    newer_ = (OPERATION_CORE_V2 / "schemas" / path_.name).read_text()
    assert newer_ == path_.read_text().replace("spec/operation-core/v1/", "spec/operation-core/v2/"), path_.name
def executable_accepted(case):
    """OPC-081 to OPC-083, OPC-086 and OPC-089, from the stated facts."""
    class Owners:
        def __contains__(self, uid):
            return uid in (0, case["effectiveUid"]) or (case["nameService"] != "unavailable" and uid not in case["accounts"])
    owners = Owners()
    file_ = case["file"]
    links = {link["path"]: link for link in case["links"]}
    inside = lambda path: path == case["projectRoot"] or path.startswith(case["projectRoot"] + "/")
    looked, rest, here, followed, good = {"/"}, case["configuredPath"].strip("/").split("/"), "/", 0, True
    while rest:
        name = rest.pop(0)
        if name in (".", ".."):
            looked.add(here)
            here = posixpath.dirname(here) if name == ".." else here
            continue
        looked.add(here)
        path = posixpath.join(here, name)
        if path in links:
            followed += 1
            assert followed <= 40, case["id"]
            good = good and links[path]["uid"] in owners and not inside(path)
            target = links[path]["target"]
            here = "/" if target.startswith("/") else here
            rest = target.strip("/").split("/") + rest
        else:
            here = path
    for path in list(looked):
        while path != "/":
            path = posixpath.dirname(path)
            looked.add(path)
    facts = {directory["path"]: directory for directory in case["directories"]}
    assert looked == set(facts), (case["id"], sorted(looked ^ set(facts)))
    for path, directory in facts.items():
        mode = int(directory["mode"], 8)
        good = good and directory["uid"] in owners and not inside(path)
        if mode & 0o022 and not (mode & 0o1000 and directory["uid"] == 0):
            good = good and case["os"] == "darwin" and not mode & 0o002 and directory["gid"] == 80
    mode = int(file_["mode"], 8)
    return bool(good and not inside(here) and not mode & 0o022 and mode & 0o111 and file_["uid"] in owners)
ancestors = json.loads((OPERATION_CORE_V2 / "fixtures/executable-ancestors.json").read_text())
for case_ in ancestors["cases"]:
    assert executable_accepted(case_) == (case_["expect"] == "accepted"), case_["id"]
for case_ in ancestors["mounts"]:  # OPC-087
    hit = any(link == case_["source"] or link.startswith(case_["source"].rstrip("/") + "/") for link in case_["links"])
    assert hit == (case_["expect"] == "refused"), case_["id"]
def account_exists(answer):  # OPC-089, Linux
    if answer["inPasswd"] or answer["inSubordinateRange"] or answer["overflowId"]:  # "unreadable" is true too
        return True
    if answer["getent"] == "missing":
        return answer["nsswitch"] not in ("absent", "files")
    return answer["getent"] != 2
def interpreter_of(case):  # OPC-097 and OPC-099
    shim = lambda path: "shims" in path.split("/")[:-1] or posixpath.basename(path) in ("volta-shim", "mise")
    programs, path, line = case["programs"], case["configuredPath"], case["line"]
    if shim(path) or (path in programs and shim(programs[path]["resolved"])):
        return "refused"
    words = (line or "#!")[2:].split()
    if not words or not words[0].startswith("/"):
        return "refused"
    resolved = programs.get(words[0], {}).get("resolved", words[0])
    if words[0] == "/usr/bin/env":
        name = words[1] if len(words) == 2 else ""
        if not name or "/" in name or "=" in name or name.startswith("-"):
            return "refused"
        folders = ([posixpath.dirname(path)] if case["role"] == "launcher" else []) + case["searchPath"]
        candidates = (programs.get(folder + "/" + name) for folder in folders)
        found = next((program for program in candidates if program and program["mayExecute"]), None)
    elif "env" in (posixpath.basename(words[0]), posixpath.basename(resolved)) or len(words) > 2:
        return "refused"
    else:
        found = programs.get(words[0])
    if found is None or found["script"] or shim(found["resolved"]):
        return "refused"
    return found["resolved"]
for case_ in ancestors["accountAnswers"]:
    assert account_exists(case_) == case_["accountExists"], case_["id"]
for case_ in ancestors["interpreters"]:
    assert interpreter_of(case_) == case_["expect"], (case_["id"], interpreter_of(case_))
ancestors = ancestors["cases"]
import re as _re
for contract_ in sorted(OPERATION_CORE_V2.parents[1].glob("*/v*/requirements.md")):
    ids_ = _re.findall(r"(?m)^\| ([A-Z]+-\d+) \|", contract_.read_text())
    twice_ = sorted(i for i in set(ids_) if ids_.count(i) > 1)
    assert not twice_, (str(contract_), twice_)
assert len({c["id"] for c in ancestors}) == len(ancestors)
print(f"Operation-core@v2 executable cases passed: {len(ancestors)}.")

# V1-04 Template metadata and rendered native configuration contracts.
template_root = TEMPLATES
template_checks = 0
def active_jsonc(path):
    return json.loads("\n".join(line for line in path.read_text().splitlines()
                                  if not line.lstrip().startswith("//")))

for name in ("minimal", "curated"):
    source = template_root / name
    metadata = json.loads((source / "devcontainer-template.json").read_text())
    assert metadata["id"] == name and metadata["version"] == "1.0.0"
    assert metadata["publisher"] == "projectious-work" and "Any" in metadata["platforms"]
    assert all(metadata[key].strip() for key in ("name", "description", "documentationURL", "licenseURL"))
    option = metadata["options"]["harness"]
    assert option["type"] == "string" and option["enum"] == ["codex", "none"] and option["default"] == "codex"
    config = active_jsonc(source / ".devcontainer" / "devcontainer.json")
    assert config["build"]["args"]["HARNESS"] == "${templateOption:harness}"
    assert config["containerUser"] == config["remoteUser"] == "aibox"
    assert config["mounts"] == ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"]
    for filename in ("Dockerfile", "install-tools.sh"):
        assert (source / ".devcontainer" / filename).is_file()
    ignored = (source / ".devcontainer" / ".gitignore").read_text().splitlines()
    assert "*.env" in ignored and "compose.local.yaml" in ignored
    dockerfile = (source / ".devcontainer" / "Dockerfile").read_text()
    assert "ARG USERNAME=aibox" in dockerfile and "USER ${USERNAME}" in dockerfile
    assert "@sha256:" in dockerfile and "snapshot.debian.org" in dockerfile
    if name == "curated":
        assert (source / ".devcontainer" / "tmux.conf").is_file()
    invalid = copy.deepcopy(metadata)
    invalid["options"]["harness"]["default"] = "shell"
    assert invalid["options"]["harness"]["default"] not in invalid["options"]["harness"]["enum"]
    template_checks += 1

for name in ("minimal", "customized", "custom-user", "bind-home"):
    example_dir = EXAMPLES / name
    config = active_jsonc(example_dir / ".devcontainer" / "devcontainer.json")
    assert config["build"] == {"dockerfile": "Dockerfile", "context": "."} and "image" not in config
    assert config["containerUser"] == config["remoteUser"]
    assert (example_dir / ".devcontainer" / "Dockerfile").is_file()
    assert (example_dir / ".devcontainer" / "install-tools.sh").is_file()
    ignored = (example_dir / ".devcontainer" / ".gitignore").read_text().splitlines()
    assert "*.env" in ignored and "compose.local.yaml" in ignored
    if name == "bind-home":
        assert config["mounts"] == [{"source": "${localWorkspaceFolder}/.aibox-home",
                                      "target": "/home/aibox", "type": "bind"}]
        ignored = (example_dir / ".gitignore").read_text().splitlines()
        assert ".aibox-home/" in ignored and ".env" in ignored
    else:
        user = "dev" if name == "custom-user" else "aibox"
        assert config["remoteUser"] == user
        assert config["mounts"] == [f"source=aibox-home-${{devcontainerId}},target=/home/{user},type=volume"]
    if name == "minimal":
        assert "customizations" not in config
    elif name == "customized":
        check("customization.schema.json", config["customizations"]["aibox"])
    if name == "custom-user":
        dockerfile = (example_dir / ".devcontainer" / "Dockerfile").read_text()
        assert "ARG USERNAME=dev" in dockerfile and "useradd --create-home" in dockerfile
    template_checks += 1
# workspace-customization@v1 interfaces.json must describe the schema it indexes.
customization_index = json.loads((WORKSPACE_CUSTOMIZATION / "interfaces.json").read_text())
customization = schemas["customization.schema.json"]
assert customization_index["schema"]["$id"] == customization["$id"]
assert (WORKSPACE_CUSTOMIZATION / customization_index["schema"]["path"]).is_file()
assert set(customization_index["sections"]) == set(customization["properties"]) - {"schemaVersion"}
assert customization["properties"]["schemaVersion"] == {"const": customization_index["schema"]["schemaVersion"]}
for dotted, values in customization_index["closedAfterBaseline"].items():
    node = customization
    for part in dotted.split("."):
        node = node["properties"][part]
    assert node["enum"] == values, dotted

# native-starters@v1 interfaces.json must describe what the checks above enforce.
starters = json.loads((NATIVE_STARTERS / "interfaces.json").read_text())
assert starters["templates"]["ids"] == ["minimal", "curated"]
assert starters["templates"]["options"]["harness"] == {"type": "string", "enum": ["codex", "none"],
                                                       "default": "codex", "buildArg": "HARNESS"}
assert starters["home"]["mount"] == "source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"
assert starters["examples"]["ids"] == ["minimal", "customized", "custom-user", "bind-home"]
assert starters["examples"]["bindHome"]["projectGitignore"] == [".aibox-home/", ".env", ".devcontainer/compose.local.yaml"]
assert set((EXAMPLES / "bind-home" / ".gitignore").read_text().splitlines()) >= set(starters["examples"]["bindHome"]["projectGitignore"])
assert all((EXAMPLES / name).is_dir() for name in starters["examples"]["ids"])
assert frozen_path(starters["customizationSchema"]["path"]).is_file()
assert (TEMPLATES.parent.parent / starters["devcontainerCli"]["archive"]).is_file()
for name in starters["templates"]["ids"]:
    for relative in starters["templates"]["files"]:
        assert (TEMPLATES / name / relative).is_file(), f"{name}: {relative}"

# credential-transfer@v1, @v2 and @v3: credentialDelivery schema, the result schema that embeds it, goldens.
import re
import credential_delivery_reference as ref
def credential_transfer_checks(tag, CT_ROOT):
    global golden
    DELIVERY, RESULT = f"credential-delivery.{tag}.schema.json", f"credential-transfer-result.{tag}.schema.json"
    ct = CT_ROOT / "fixtures"
    classify = lambda doc: ref.classify(doc, v3=tag == "v3")
    def golden_check(source, expected_path, text=None):
        global golden
        doc = json.loads(ref.strip_jsonc(text if text is not None else source.read_text()))
        produced, truncated = classify(doc)
        assert not truncated, source
        assert produced == json.loads(expected_path.read_text()), f"golden differs: {source.name} / {expected_path.name}"
        check(DELIVERY, produced)
        golden += 1
    golden_check(ct / "classification/devcontainer.json", ct / "classification/expected.json")
    golden_check(ct / "malicious-project/.devcontainer/devcontainer.json", ct / "credential-delivery/malicious-project.expected.json")
    canary_template = (ct / "canary-project/.devcontainer/devcontainer.json").read_text()
    golden_check(None, ct / "canary-project/expected.json", re.sub(r"@@CANARY_(\d)@@", lambda m: "AIBOX-CANARY-" + m.group(1) * 32, canary_template))
    for name in ["credential-file-bind", "credential-agent", "credential-env", "credential-sops"]:
        golden_check(ct / f"examples/{name}.devcontainer.json", ct / f"examples/{name}.expected.json")
    kinds_seen = {e["kind"] for e in json.loads((ct / "classification/expected.json").read_text())}
    assert kinds_seen == set(json.loads((CT_ROOT / "interfaces.json").read_text())["inspection"]["credentialDelivery"]["kinds"]), "classification fixture must exercise every kind"
    check(DELIVERY, [])
    for entry in json.loads((ct / "credential-delivery/invalid-entries.json").read_text()):
        check(DELIVERY, [entry], False)
    check(DELIVERY, [json.loads((ct / "classification/expected.json").read_text())[0]] * 257, False)
    result_schema = schemas[RESULT]
    embedded = result_schema["$defs"]["inspect_workspace"]["properties"]["credentialDelivery"]
    standalone = {k: v for k, v in schemas[DELIVERY].items() if k not in ("$schema", "$id", "title", "description")}
    assert embedded == standalone, "embedded credentialDelivery differs from schemas/credential-delivery.schema.json"
    data_schema = {"$schema": result_schema["$schema"], "$ref": "#/$defs/inspect_workspace", "$defs": result_schema["$defs"]}
    data_validator = Draft202012Validator(data_schema, format_checker=FormatChecker())
    base_data = dict(state="unknown", resources=[], configuration=[], observedAt=t)
    def data_ok(extra, valid):
        global golden
        assert bool(list(data_validator.iter_errors(dict(base_data, **extra)))) != valid, extra
        golden += 1
    data_ok({}, True)
    data_ok(dict(settingsSources=[], credentialDelivery=[]), True)
    data_ok(dict(settingsSources=[], credentialDelivery=[], credentialDeliveryTruncated=True), True)
    data_ok(dict(credentialDelivery=[]), False)
    data_ok(dict(settingsSources=[]), False)
    data_ok(dict(settingsSources=[], credentialDelivery=[], credentialDeliveryTruncated=False), False)
    data_ok(dict(settingsSources=[], credentialDeliveryTruncated=True), False)
    ct_spec = json.loads((CT_ROOT / "interfaces.json").read_text())
    cdi = ct_spec["inspection"]["credentialDelivery"]
    props = standalone["items"]["properties"]
    assert cdi["kinds"] == props["kind"]["enum"] and cdi["sourceForm"] == props["sourceForm"]["enum"] and cdi["access"] == props["access"]["enum"]
    for mode, info in ct_spec["modes"].items():
        assert set(info["allowedLocations"]) <= set(ct_spec["scanLocations"]), mode
    assert not {"runtime_inspect_labels", "evidence"} & {x for info in ct_spec["modes"].values() for x in info["allowedLocations"]}
    wrong = ct / "classification/wrong-types.json"
    if wrong.is_file():
        for case in json.loads(wrong.read_text()):
            produced, _ = classify(case["definition"])
            assert produced == case["expected"], f"wrong-types case differs: {case['name']}"
            check(DELIVERY, produced)
            golden += 1
        # fuzz-style: the reference returns a result, and a schema-valid one, for wrong-typed values of every scope member
        scalars = [None, True, False, 0, 1.5, "", "x", "type=bind,source=/etc,target=/x", [], {}, [None], [[]], [{}], [5], {"a": None}, {"a": []}, {"a": 5},
                   [{"type": 5, "source": [], "target": {}}], [{"type": "bind", "source": None, "target": ["/w", "src=/e"]}]]
        members = ["mounts", "workspaceMount", "containerEnv", "remoteEnv", "runArgs", "privileged", "capAdd", "securityOpt", "initializeCommand", "dockerComposeFile", "features", "build"]
        for member in members:
            for value in scalars:
                produced, _ = classify({member: value})
                assert isinstance(produced, list), (member, value)
                check(DELIVERY, produced)
                golden += 1
        for sub in ("args", "options", "cacheFrom"):
            for value in scalars:
                check(DELIVERY, classify({"build": {sub: value}})[0])
        for value in scalars:
            check(DELIVERY, classify({"features": {"f": value}})[0])
            check(DELIVERY, classify(value if isinstance(value, dict) else {"x": value})[0])
        assert classify([1, 2])[0] == [] and classify("x")[0] == []
    print(f"Credential-transfer@{tag} contracts passed: {golden} golden and schema checks so far, interface/schema agreement.")
    return golden
golden = 0
for tag, root in CT_VERSIONS.items():
    credential_transfer_checks(tag, root)

# environment-lifecycle@v4: the comparison of LC-382 and the forms of LC-388 and LC-389, as interfaces.json states them.
def lc_compare(answer):
    import re as _re
    document = answer["files"][".devcontainer/devcontainer.json"]
    if isinstance(document, str):  # read as a reader that ends a line comment at a line feed only
        document = json.loads(_re.sub(r"(?<!:)//[^\n]*", "", document))
    root, env = answer["root"], answer["environment"]
    base = root.rsplit("/", 1)[-1]
    compose = "dockerComposeFile" in document
    folder = None

    def variable(found):
        name, *args = found.group(1).split(":")
        if name in ("env", "localEnv") and args:
            return env[args[0]] if args[0] in env else (args[1] if len(args) > 1 else "")
        values = {"localWorkspaceFolder": root, "localWorkspaceFolderBasename": base}
        if folder is not None:
            values.update(containerWorkspaceFolder=folder, containerWorkspaceFolderBasename=folder.rsplit("/", 1)[-1])
        return values.get(name, found.group(0))

    def substitute(value):
        if isinstance(value, str):
            return _re.sub(r"\$\{(.*?)\}", variable, value)
        if isinstance(value, list):
            return [substitute(item) for item in value]
        return {key: substitute(item) for key, item in value.items()} if isinstance(value, dict) else value

    configured = document.get("workspaceFolder")
    folder = substitute(configured) if isinstance(configured, str) else ("/" if compose else "/workspaces/" + base)
    expected = json.loads(json.dumps(document))
    if expected.get("extensions") or expected.get("settings") or "devPort" in expected:
        vscode = expected.setdefault("customizations", {}).setdefault("vscode", {})
        if expected.get("extensions"):
            vscode["extensions"] = vscode.get("extensions", []) + expected.pop("extensions")
        if expected.get("settings"):
            vscode["settings"] = {**expected.pop("settings"), **vscode.get("settings", {})}
        if "devPort" in expected and "devPort" not in vscode:
            vscode["devPort"] = expected.pop("devPort")
    expected = substitute(expected)
    actual = answer["configuration"]
    differs = sorted(m for m in set(expected) | set(actual) if m not in expected or m not in actual or expected[m] != actual[m])
    workspace = {"workspaceFolder": folder}
    if "workspaceMount" in document:
        workspace["workspaceMount"] = substitute(document["workspaceMount"])
    elif not compose:
        workspace["workspaceMount"] = f"type=bind,source={root},target=/workspaces/{base}"
    return differs + sorted("workspace." + m for m in ("workspaceFolder", "workspaceMount") if workspace.get(m) != answer["workspace"].get(m))

def lc_cli_user(text, images, args=None, target=None):
    """writtenValues.imageUser.cliReading: the user that the pinned CLI writes,
    or None where it is undetermined."""
    import re as _re
    import unicodedata as _unicode

    class Undetermined(Exception):
        pass

    for at, char in enumerate(text):
        kind = _unicode.category(char)
        if ((kind == "Cc" and char not in "\t\n" and not (char == "\r" and text[at + 1:at + 2] == "\n"))
                or (kind in ("Zs", "Zl", "Zp") and char != " ")
                or (char == "\ufeff" and at) or char in "\u017f\u212a"):
            return None
    prototype = set("constructor hasOwnProperty isPrototypeOf propertyIsEnumerable toLocaleString toString valueOf "
                    "__proto__ __defineGetter__ __defineSetter__ __lookupGetter__ __lookupSetter__".split())
    platform = {side + name for side in ("BUILD", "TARGET") for name in ("PLATFORM", "OS", "ARCH", "VARIANT")}
    args = args or {}
    flags = _re.IGNORECASE | _re.MULTILINE | _re.ASCII
    instruction = _re.compile(r'^\s*(ARG|ENV|USER)\s+([^\s=]+)([ =]+("(\S+)"|(\S+)))?', flags)
    parts = _re.split(r"(?=^[\t ]*FROM)", text, flags=flags)
    head = "" if _re.match(r"[\t ]*FROM", parts[0], flags) else parts.pop(0)
    preamble = {"body": instruction.findall(head), "preamble": True}
    stages, labels = [], {}
    for part in [p for p in parts if p]:
        found = _re.search(r'^\s*FROM\s+(--platform=\S+\s+)?("?[^\s]+"?)(\s+AS\s+([^\s]+))?', part, flags)
        stages.append({"image": found[2].strip("\"'") if found else "unknown", "body": instruction.findall(part), "preamble": False})
        if found and found[4]:
            labels[found[4]] = stages[-1]

    def stage_of(name):
        if name in prototype:
            raise Undetermined
        return labels.get(name)

    def expand(value, part, before, env):
        def one(m):
            name, scope, position, arguments = m[1], part, before, True
            if name in prototype:
                raise Undetermined
            while True:
                for i in range(position - 1, -1, -1):
                    word, key, rest = scope["body"][i][0].upper(), scope["body"][i][1], scope["body"][i][4] or scope["body"][i][5]
                    if key != name:
                        continue
                    if word == "USER":
                        raise Undetermined
                    if word == "ENV":
                        result = expand(rest, scope, i, env)
                        break
                    given = args.get(name)  # an empty value is a value
                    if arguments and (given is not None or rest):
                        if "$" in (given or ""):
                            raise Undetermined
                        result = expand(rest if given is None else given, scope, i, env)
                        break
                else:
                    if scope["preamble"]:
                        if name not in env and name in platform:
                            raise Undetermined
                        result = env.get(name, "")
                        break
                    scope = stage_of(expand(scope["image"], preamble, len(preamble["body"]), env)) or preamble
                    position, arguments = len(scope["body"]), scope["preamble"]
                    continue
                break
            if m[2] == "-":
                return (result or m[3]).strip("\"'")
            if m[2] == "+":
                return (m[3] if result else "").strip("\"'")
            return result
        return _re.sub(r"\$\{?([A-Za-z0-9_]+)(?::([-+])([^}]+))?\}?", one, value)

    try:
        for label in labels:
            stage_of(label)
        start = stage_of(target) if target else (stages[-1] if stages else None)
        if start is None:
            return "root"
        part, seen = start, []
        while True:
            seen.append(part)
            base = expand(part["image"], preamble, len(preamble["body"]), {})
            part = stage_of(base)
            if part is None:
                break
            if part in seen:
                return None
        if base not in images:
            return None
        env = dict(entry.split("=", 1) for entry in images[base].get("env", []))
        part = start
        while part is not None:
            users = [i for i, entry in enumerate(part["body"]) if entry[0].upper() == "USER"]
            if users:
                user = expand(part["body"][users[-1]][1], part, users[-1], env)
                return user or images[base].get("user") or "root"
            part = stage_of(expand(part["image"], preamble, len(preamble["body"]), env))
        return images[base].get("user") or "root"
    except Undetermined:
        return None

def lc_one_value(text, images, args=None, target=None):
    """writtenValues.imageUser.dockerfileVariables: the user of a Dockerfile whose
    variables have one value, or None where one of them is undetermined."""
    import re as _re
    import shlex as _shlex

    class Undetermined(Exception):
        pass

    args = args or {}
    proxy = {name + "_PROXY" for name in ("HTTP", "HTTPS", "FTP", "NO", "ALL")}
    engine = {side + name for side in ("BUILD", "TARGET") for name in ("PLATFORM", "OS", "ARCH", "VARIANT")} | {"PATH", "TARGETSTAGE"}
    preamble, stages, labels, until, body = [], [], {}, None, None
    number = 0
    for line in text.lstrip("\ufeff").replace("\r\n", "\n").replace("\\\n", " ").split("\n"):
        if until:
            until = None if line.strip() == until else until
            continue
        heredoc = _re.search(r"<<-?[\"']?(\w+)", line)
        until = heredoc[1] if heredoc else None
        if stages and _re.match(r"[ \t]*ONBUILD[ \t]+(ARG|ENV|USER)\b", line, _re.IGNORECASE):
            stages[-1]["onbuild"] = True
        found = _re.match(r"[ \t]*(FROM|ARG|ENV|USER)[ \t]+(.*?)[ \t]*$", line, _re.IGNORECASE)
        if not found:
            continue
        word, rest = found[1].upper(), found[2]
        number += 1
        if word == "FROM":
            parts = [p for p in rest.split() if not p.startswith("--")]
            body = []
            stages.append({"image": parts[0].strip("\"'"), "body": body, "at": len(stages), "onbuild": False})
            if len(parts) > 2 and parts[1].upper() == "AS":
                labels[parts[2]] = len(stages) - 1
        elif word == "USER":
            if body is not None:
                body.append((word, "", rest, number))
        else:
            first = rest.split(None, 1)
            if word == "ENV" and "=" not in first[0]:
                pairs = [(first[0], first[1] if len(first) > 1 else "")]
            else:
                pairs = [(p.partition("=")[0], p.partition("=")[2] if "=" in p else None) for p in _shlex.split(rest)]
            (preamble if body is None else body).extend((word, name, value, number) for name, value in pairs)

    def expand(value, look):
        return _re.sub(r"\$(?:\{([A-Za-z0-9_]+)(?::([-+])([^}]*))?\}|([A-Za-z0-9_]+))",
                       lambda m: look(m[1] or m[4], m[2], m[3]), value)

    def pick(name, operator, word, definitions, visible, active):
        if name.upper() in proxy or name in engine or name in active or (operator and "$" in word):
            raise Undetermined
        values = set()
        for kind, value, look in definitions:
            if kind == "ARG" and args.get(name) is not None:
                if "$" in args[name]:
                    raise Undetermined
                values.add(args[name])
            elif value is not None:
                values.add(value if look is None else expand(value, look(active | {name})))
        if not values:
            if operator != "-":
                raise Undetermined
            return word.strip("\"'")
        if len(values) > 1 or not visible:
            raise Undetermined
        result = values.pop()
        if operator == "-":
            return (result or word).strip("\"'")
        if operator == "+":
            return (word if result else "").strip("\"'")
        return result

    def same_instruction(entries, end, name):
        if end < len(entries) and any(e[1] == name and e[3] == entries[end][3] for e in entries[:end]):
            raise Undetermined

    def before_from(end, active=frozenset()):
        def look(name, operator, word):
            same_instruction(preamble, end, name)
            found = [(k, v, (lambda a, i=i: before_from(i, a))) for i, (k, n, v, _) in enumerate(preamble[:end]) if n == name]
            return pick(name, operator, word, found, True, active)
        return look

    def base_of(stage):
        image = expand(stage["image"], before_from(len(preamble)))
        return image, labels.get(image) if labels.get(image, stage["at"]) < stage["at"] else None

    try:
        start = labels.get(target) if target else (len(stages) - 1 if stages else None)
        if start is None:
            return None if target else "root"
        chain = [stages[start]]
        while True:
            image, parent = base_of(chain[-1])
            if parent is None:
                break
            chain.append(stages[parent])
        if image not in images:
            return None
        if any(stage["onbuild"] for stage in chain[1:]):
            return None
        env = dict(entry.split("=", 1) for entry in images[image].get("env", []))
        if any(t.split()[0].upper() in ("ARG", "ENV", "USER") for t in images[image].get("onbuild", [])):
            return None

        def within(level, end, active=frozenset()):
            def look(name, operator, word):
                found = [(k, v, (lambda a, i=i: before_from(i, a))) for i, (k, n, v, _) in enumerate(preamble) if n == name]
                same_instruction(chain[level]["body"], end, name)
                visible = name in env
                for at, stage in enumerate(chain):
                    for i, (kind, n, value, _) in enumerate(stage["body"]):
                        if n != name or kind == "USER" or at < level or at == level and i >= end:
                            continue
                        found.append((kind, value, lambda a, at=at, i=i: within(at, i, a)))
                        own = args.get(name) is not None or value is not None or any(p[1] == name and (p[2] is not None) for p in preamble)
                        visible = visible or kind == "ENV" or at == level and own
                if name in env:
                    found.append(("ENV", env[name], None))
                return pick(name, operator, word, found, visible, active)
            return look

        for level, stage in enumerate(chain):
            users = [i for i, entry in enumerate(stage["body"]) if entry[0] == "USER"]
            if users:
                user = expand(stage["body"][users[-1]][2], within(level, users[-1]))
                return user or "root"
        return images[image].get("user") or "root"
    except (Undetermined, ValueError, IndexError):
        return None

def compose_path(value):
    """The form of a bind path of a Compose definition; Python has no \\p{...}."""
    import unicodedata as _unicode
    def permitted(char):
        kind = _unicode.category(char)
        return char in " ._/+@%~()[]{}!&'" or kind[0] in "LMN" or kind in ("So", "Pd", "Pi", "Pf")
    return value.startswith("/") and all(permitted(c) for c in value) and not value.endswith(" ")

def base_label(text, check_label, found):
    """writtenValues.baseLabel without build.target, for the Dockerfiles of the attack cases."""
    import re as _re
    import unicodedata as _unicode
    for at, char in enumerate(text):
        kind = _unicode.category(char)
        if ((kind == "Cc" and char not in "\t\n" and not (char == "\r" and text[at + 1:at + 2] == "\n"))
                or (kind in ("Zs", "Zl", "Zp") and char != " ") or (char == "\ufeff" and at) or char in "\u017f\u212a"):
            return found.append("characters")
    flags = _re.IGNORECASE | _re.MULTILINE | _re.ASCII
    form = r'FROM\s+(?:--platform=\S+\s+)?("?[^\s]+"?)(?:\s+AS\s+([^\s]+))?'
    lines = _re.findall(r"^\s*FROM.*", text, flags)
    cli = _re.search(form, lines[-1], flags) if lines else None
    docker, until = None, None
    for line in text.replace("\\\n", " ").splitlines():  # continuations joined, heredoc bodies left out
        if until:
            until = None if line.strip() == until else until
            continue
        docker = _re.match(r"\s*" + form, line, flags) or docker
        heredoc = _re.search(r"<<-?[\"']?(\w+)", line)
        until = heredoc[1] if heredoc else None
    if not cli or not docker or cli.groups() != docker.groups():
        return found.append("last FROM")
    if cli[2]:
        check_label(cli[2])

def line_ends(files):
    """writtenValues.lineEnds over the files of an attack case."""
    import re as _re
    forbidden = _re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff]")
    def walk(value):
        if isinstance(value, dict):
            return any(walk(k) or walk(v) for k, v in value.items())
        if isinstance(value, list):
            return any(walk(v) for v in value)
        return isinstance(value, str) and bool(forbidden.search(value))
    found = []
    for name, content in files.items():
        if name.endswith("compose.yaml") and isinstance(content, dict):
            found += [name] if walk(content) else []
        elif name.endswith(".env") and isinstance(content, str):
            text = content[1:] if content.startswith("\ufeff") else content
            if forbidden.search(text.replace("\r\n", "\n")) or ('"' in text and _re.search(r"\\[abfrv0]", text)):
                found.append(name)
    return found

def lc_refused(forms, side):
    import re as _re
    found = []
    form, mount = forms["forms"], forms["mount"]
    files = side.get("files", {})
    found += line_ends(files)
    for name, content in files.items():  # writtenValues.dateLike
        if name.endswith("compose.yaml") and isinstance(content, dict):
            for service in content.get("services", {}).values():
                build = service.get("build")
                values = [service.get("image"), service.get("user"), build.get("target") if isinstance(build, dict) else None]
                found += [name for value in values if isinstance(value, str) and _re.match(r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}", value)]

    def fill(value):
        value = value.replace("${devcontainerId}", "x" * 52).replace("${localWorkspaceFolder}", "/ROOT").replace("${localWorkspaceFolderBasename}", "ROOT")
        value = _re.sub(r"\$\{containerWorkspaceFolder[^}]*\}", "/w", value)
        value = _re.sub(r"\$\{(local)?[Ee]nv:[^}]*\}", "/home/user", value)
        return _re.sub(r"<[A-Za-z]+>", "/placeholder", value)

    def check(name, value, label):
        match = compose_path if name == "bind source and target of a mount, Compose definition" else lambda text: _re.fullmatch(form[name][1:-1], text)
        if not isinstance(value, str) or not match(fill(value)):
            found.append(label)

    def keys(value):
        if isinstance(value, dict):
            return any(k in ("__proto__", "constructor", "prototype") or keys(v) for k, v in value.items())
        return isinstance(value, list) and any(keys(v) for v in value)

    def one_mount(entry, compose, label):
        if isinstance(entry, str):
            fields = {}
            for part in fill(entry).split(","):
                if part in ("readonly", "ro"):
                    key, value = "readonly", "true"
                elif part.count("=") == 1 and part.split("=")[0] in mount["keys"] and part.split("=")[1]:
                    key, value = part.split("=")
                else:
                    return found.append(label)
                key = {"src": "source", "dst": "target", "destination": "target", "ro": "readonly"}.get(key, key)
                if key in fields:
                    return found.append(label)
                fields[key] = value
        else:
            if not isinstance(entry, dict) or set(entry) - {"type", "source", "target", "external"}:
                return found.append(label)
            fields = entry
        kind = fields.get("type", "volume")
        if kind not in ("bind", "volume", "tmpfs") or "target" not in fields or (compose and "readonly" in fields):
            return found.append(label)
        path_form = "bind source and target of a mount" + (", Compose definition" if compose else "")
        check(path_form, fields["target"], label)
        if kind == "tmpfs" and "source" in fields or kind == "bind" and "source" not in fields:
            return found.append(label)
        if "source" in fields:
            check(path_form if kind == "bind" else "volume source of a mount", fields["source"], label)

    def evaluated(value):
        # writtenValues.imageUser.composeVariables; None where the value cannot be determined
        env = {}
        for name in (".devcontainer/.env", ".env"):
            here = {}
            for line in files.get(name, "").splitlines():
                m = _re.fullmatch(r'([A-Za-z_]\w*)=("[A-Za-z0-9._/:@+-]*"|\'[A-Za-z0-9._/:@+-]*\'|[A-Za-z0-9._/:@+-]*)', line)
                if m:
                    here[m[1]] = m[2].strip("\"'")
                elif _re.match(r"[A-Za-z_]\w*=", line):
                    here[line.split("=")[0]] = None
            for key, item in here.items():
                env[key] = None if key in env and env[key] != item else item
        unknown = []

        def replace(m):
            if m[0] == "$$":
                return "$"
            name, operator, word = m[1] or m[4], m[2], m[3]
            if name is None or (name in env and env[name] is None):
                unknown.append(m[0])
                return ""
            if name in env and (env[name] or operator != ":-"):
                return env[name]
            if operator is None:
                unknown.append(m[0])
            return word or ""

        result = _re.sub(r"\$\$|\$(?:\{([A-Za-z_]\w*)(?:(:-|-)([^${}]*))?\}|([A-Za-z_]\w*))|\$", replace, value)
        return None if unknown else result

    documents = []
    for name, content in files.items():
        if name.endswith(".json") and isinstance(content, str):
            try:
                content = json.loads(content)
            except ValueError:
                continue
        if name.endswith(".json") and keys(content):
            found.append("key")
        if name.endswith("devcontainer.json") or name.endswith("devcontainer-feature.json"):
            documents.append(content)
    main = files.get(".devcontainer/devcontainer.json", {})
    compose = isinstance(main, dict) and "dockerComposeFile" in main
    if "mergedConfiguration" in side:
        merged = dict(side["mergedConfiguration"])
        merged["entrypoint"] = merged.pop("entrypoints", [])
        documents.append(merged)
    for document in documents:
        if not isinstance(document, dict):
            continue
        for member in ("containerUser", "remoteUser"):
            if member in document:
                check("containerUser, remoteUser", document[member], member)
        for key, value in (document.get("containerEnv") or {}).items():
            check("name in containerEnv", key, "containerEnv")
            check("value in containerEnv", value, "containerEnv")
        for member, name in (("capAdd", "element of capAdd"), ("securityOpt", "element of securityOpt"), ("runArgs", "element of runArgs, string in appPort")):
            for value in document.get(member) or []:
                check(name, value, member)
        entry = document.get("entrypoint", [])
        for value in entry if isinstance(entry, list) else [entry]:
            check("entrypoint", value, "entrypoint")
        for value in document.get("mounts") or []:
            one_mount(value, compose, "mounts")
    if compose:
        text = files.get(".devcontainer/compose.yaml")
        if isinstance(text, str):
            # the capture of ECMAScript ^\s*(version:.*)$ with flag m
            space = "\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
            line = _re.search("(?:^|(?<=[\n\r\u2028\u2029]))[%s]*(version:[^\n\r\u2028\u2029]*)" % space, text)
            if line:
                check("first line of the first Compose file that matches ^\\s*version:", line[1], "version")
        elif isinstance(text, dict):
            service = text.get("services", {}).get(main.get("service"), {})
            build = service.get("build")
            if isinstance(service.get("image"), str):
                check("image of the primary service, evaluated as imageUser.composeVariables says", evaluated(service["image"]), "image")
            dockerfile = files.get(".devcontainer/Dockerfile")
            if isinstance(build, dict) and "target" not in build and isinstance(dockerfile, str):
                base_label(dockerfile, lambda label: check("stage label that the CLI takes for the base image, Compose definition with a build", label, "label"), found)
            if isinstance(build, dict) and "target" in build:
                value = build["target"]
                check("build.target of the primary service, evaluated as imageUser.composeVariables says", evaluated(value) if isinstance(value, str) else value, "build.target")
    return found

# environment-lifecycle@v2 to @v4: schemas, fixtures, interface/schema agreement.
def lifecycle_checks(tag, prefix, root):
    global count
    load = lambda rel: json.loads((root / rel).read_text())
    idx = load("fixtures/INDEX.json")
    spec = load("interfaces.json")
    for rel in idx["valid"]["results"]:
        check(prefix + "-result.schema.json", load(rel))
    for rel in idx["valid"]["invalidResults"]:
        check(prefix + "-result.schema.json", load(rel), False)
    for rel in idx["valid"]["scenarios"]:
        sc = load(rel)
        check(prefix + "-scenario.schema.json", sc)
        for st in sc["steps"]:
            assert (root / "fixtures" / st["expect"]["result"]).is_file(), (rel, st["expect"]["result"])
    for rel in idx["valid"]["records"]:
        check(prefix + "-record.schema.json", load(rel))
    for rel in idx["valid"]["evidence"]:
        check(prefix + "-evidence.schema.json", load(rel))
    for rel in idx["valid"]["invalidEvidence"]:
        check(prefix + "-evidence.schema.json", load(rel), False)
    for case in load("fixtures/policy/invalid.json"):
        if case["rule"] == "schema":
            check(prefix + "-policy.schema.json", case["document"], False)
        else:
            check(prefix + "-policy.schema.json", case["document"])
    check(prefix + "-policy.schema.json", load("fixtures/policy/operator-policy.valid.json"))
    check(prefix + "-policy.schema.json", load("fixtures/policy/operator-policy.grants.json"))
    check("operator-policy.schema.json", load("fixtures/policy/operator-policy.valid.json"))
    for rel in idx["valid"]["requests"]:
        check(prefix + "-request.schema.json", load(rel))
        check("operation-request.schema.json", load(rel), "purge" not in rel)
    for rel in idx["valid"]["invalidRequests"]:
        check(prefix + "-request.schema.json", load(rel), False)
    import hashlib as _hl
    def _devid(root_, cfg_):
        text = json.dumps({"devcontainer.config_file": cfg_, "devcontainer.local_folder": root_}, separators=(",", ":"))
        n_, out_ = int.from_bytes(_hl.sha256(text.encode()).digest(), "big"), ""
        while n_:
            out_ = "0123456789abcdefghijklmnopqrstuv"[n_ % 32] + out_
            n_ //= 32
        return out_.rjust(52, "0")
    golden_ids = load("fixtures/devcontainer-id/golden.json")
    for case_ in golden_ids["cases"]:
        assert case_["devcontainerId"] == _devid(case_["root"], case_["configPath"]) and case_["homeVolume"] == "aibox-home-" + case_["devcontainerId"], case_
    normalized_home = next(c_["homeVolume"] for c_ in golden_ids["cases"] if c_["root"] == "/ROOT")
    for rel in idx["files"]:
        if rel.startswith("fixtures/") and rel.endswith(".json") and "devcontainer-id" not in rel and not rel.startswith("fixtures/definitions/"):
            assert "aibox-home-" not in (root / rel).read_text().replace(normalized_home, "").replace("aibox-home-lc", "") or "invalid" in rel, rel
    # interface/schema agreement
    result = schemas[prefix + "-result.schema.json"]
    assert set(spec["errors"]["codes"]) == set(result["properties"]["error"]["properties"]["code"]["enum"]), "error codes differ from schema"
    assert set(spec["errors"]["codes"]) >= set(idx["errorCodeScenarios"]), "scenario for an unknown code"
    assert set(spec["errors"]["codes"]) - set(idx["errorCodeScenarios"]) == {"internal_error"}
    reqs = (root / "requirements.md").read_text()
    jr = (root / "journeys.md").read_text()
    import re as _re
    ids = set(_re.findall(r"^\| (LC-\d{3}) \|", reqs, _re.M))
    jids = set(_re.findall(r"^### (J-LC-\d{2}):", jr, _re.M))
    refs = set(_re.findall(r"J-LC-\d{2}", reqs))
    assert refs <= jids, refs - jids
    assert jids <= set(_re.findall(r"J-LC-\d{2}", reqs)), "journey without requirement"
    assert set(_re.findall(r"LC-\d{3}", jr)) <= ids, "journey cites unknown requirement"
    print(f"Environment-lifecycle@{tag} contracts passed: {len(ids)} requirements, {len(jids)} journeys, {len(idx['files'])} fixture files.")
for tag, (prefix, lc_root) in LC_VERSIONS.items():
    lifecycle_checks(tag, prefix, lc_root)
# environment-lifecycle from v5: LC-391 over the stated file identities.
def macos_mount_refused(rules, source, absent=()):
    import unicodedata as _unicode
    identity = {path: value for path, value in rules["identity"].items() if path not in absent}
    def missing(path):  # how many last names lead to no existing path
        count = 0
        while path not in identity and path != "/":
            path, count = posixpath.dirname(path), count + 1
        return count
    def same(a, b):
        count, names = max(missing(a), missing(b)), []
        for _ in range(count):
            if "/" in (a, b):
                return False
            names.append(tuple(_unicode.normalize("NFD", posixpath.basename(path)).casefold() for path in (a, b)))
            a, b = posixpath.dirname(a), posixpath.dirname(b)
        return identity[a] == identity[b] and all(x == y for x, y in names)
    def chain(path):
        while True:
            yield path
            if path == "/":
                return
            path = posixpath.dirname(path)
    if any(same(source, path) for path in rules["refusedAlways"]):
        return True
    if any(same(source, path) for protected in rules["protected"] for path in chain(protected) if path != "/"):
        return True
    return any(same(path, inside) for path in chain(source) for inside in rules["protectedDirectories"])
for tag, lc_root in (("v5", ENVIRONMENT_LIFECYCLE_V5), ("v6", ENVIRONMENT_LIFECYCLE_V6)):
    macos_ = json.loads((lc_root / "fixtures/protected/macos-mounts.json").read_text())
    for case_ in macos_["cases"]:
        assert macos_mount_refused(macos_, case_["source"], case_.get("absent", ())) == (case_["expect"] == "refused"), (tag, case_["id"])
    print(f"Environment-lifecycle@{tag} macOS mount cases passed: {len(macos_['cases'])}.")
# environment-lifecycle@v4 only: attack cases, their engine states and the new record members.
def lifecycle_v4_checks():
    import re as _re
    root = ENVIRONMENT_LIFECYCLE_V4
    load = lambda rel: json.loads((root / rel).read_text())
    idx = load("fixtures/INDEX.json")
    listed = set(idx["files"])
    present = {p.relative_to(root).as_posix() for p in (root / "fixtures").rglob("*") if p.is_file()} - {"fixtures/INDEX.json"}
    assert listed == present, ("fixtures/INDEX.json files", sorted(listed ^ present))
    for rel in idx["valid"]["invalidRecords"]:
        check("lc4-record.schema.json", load(rel), False)
    attacks, states = load("fixtures/attacks.json"), load("fixtures/engine-states.json")
    check("lc4-attack-cases.schema.json", attacks)
    check("lc4-engine-states.schema.json", states)
    ids = set(_re.findall(r"^\| (LC-\d{3}) \|", (root / "requirements.md").read_text(), _re.M))
    jids = set(_re.findall(r"^### (J-LC-\d{2}):", (root / "journeys.md").read_text(), _re.M))
    codes = set(load("interfaces.json")["errors"]["codes"])
    used = set()
    for case in attacks["cases"]:
        assert case["requirement"] in ids and case["journey"] in jids, case["id"]
        assert case["code"] in codes | {None, "usage_error"}, case["id"]
        assert case["attack"] != case.get("twin"), case["id"]
        used |= {side["engine"] for side in (case["attack"], case.get("twin", {})) if "engine" in side}
    # trust-boundary@v1 keeps only the cases that this version does not hold; they use the same engine states
    tb = root.parents[1] / "trust-boundary/v1"
    tb_cases = json.loads((tb / "fixtures/attacks.json").read_text())["cases"]
    tb_ids = set(_re.findall(r"^\| (TR-\d{3}) \|", (tb / "requirements.md").read_text(), _re.M))
    tb_jids = set(_re.findall(r"^### (J-TR-\d{2}):", (tb / "journeys.md").read_text(), _re.M))
    for case in tb_cases:
        assert case["requirement"] in tb_ids and case["journey"] in tb_jids, case["id"]
        assert case["code"] in codes | {None, "usage_error"}, case["id"]
        assert case["attack"] != case["twin"], case["id"]
        used |= {side["engine"] for side in (case["attack"], case["twin"]) if "engine" in side}
    assert not {c["id"] for c in tb_cases} & {c["id"] for c in attacks["cases"]}, "a case is in both attack files"
    assert used == set(states["states"]), ("engine states", sorted(used ^ set(states["states"])))
    # LC-382: the stated comparison holds on the recorded answers of the pinned CLI
    for rel in idx["cliAnswers"]:
        answer = load(rel)
        differs = lc_compare(answer)
        assert differs == answer["differingMembers"], (rel, differs)
        assert bool(differs) == (answer["expect"] == "differs"), rel
    # LC-390: cliReading gives what the pinned CLI wrote, or calls it undetermined,
    # and `expect` follows from it and from the user by Docker's rules
    for recorded_ in load("fixtures/cli-generated/image-user.json")["cases"]:
        read = lc_cli_user(recorded_["dockerfile"], recorded_["images"], recorded_.get("args"), recorded_.get("target"))
        assert read is None or read == recorded_["writtenUser"], (recorded_["id"], read)
        one = lc_one_value(recorded_["dockerfile"], recorded_["images"], recorded_.get("args"), recorded_.get("target"))
        assert read is None or one is None or one == recorded_["userByDocker"], (recorded_["id"], one)
        accepted = read is not None and read == one == recorded_["userByDocker"] and recorded_.get("lastFromAsByDocker", True)
        accepted = accepted and bool(re.fullmatch(load("interfaces.json")['writtenValues']['forms']['containerUser, remoteUser'], read))
        assert accepted == (recorded_["expect"] == "accepted"), (recorded_["id"], read)
    # LC-388 and LC-389: no twin holds a refused key or value, and every attack of these cases does
    forms = load("interfaces.json")["writtenValues"]
    for case in attacks["cases"]:
        for side in [name for name in ("attack", "twin") if name in case]:
            found = lc_refused(forms, case[side])
            if side == "twin":
                assert not found, (case["id"], side, found)
            elif case["id"] == "image-user-two-definitions":
                pass
            elif case["requirement"] in ("LC-388", "LC-389"):
                assert found, (case["id"], side)
    for path in sorted((root / "fixtures/definitions").rglob("devcontainer.json")) + sorted(EXAMPLES.rglob("devcontainer.json")):
        try:
            document = json.loads(_re.sub(r"(?m)^\s*//.*$", "", path.read_text()))
        except ValueError:
            continue
        found = lc_refused(forms, {"files": {".devcontainer/devcontainer.json": document}})
        assert not found or "refused" in path.parts[-3], (str(path), found)
    old_fixtures = load("fixtures/INDEX.json")["valid"]["records"]
    for rel in old_fixtures:
        record = load(rel)
        newer = any(key in record for key in ("inputFiles", "delegatedCall", "pausedContainers"))
        check("lc-record.schema.json", record, not newer)  # an older aibox reads an old record and refuses a newer one
    assert len({c["id"] for c in attacks["cases"]}) == len(attacks["cases"]), "duplicate attack case id"
    two = {case["id"]: case for case in attacks["cases"]}["image-user-two-definitions"]
    for side, user in (("attack", None), ("twin", "global")):
        text = two[side]["files"][".devcontainer/Dockerfile"]
        image = text.split("FROM ")[1].split("\n")[0]
        assert lc_one_value(text, {image: {"env": ["FROMIMG=envuser"]}}) == user, ("image-user-two-definitions", side)
    by_id = {case["id"]: case for case in attacks["cases"]}
    for name in ("same-instruction", "parent-argument", "empty", "onbuild"):
        for side, taken in (("attack", False), ("twin", True)):
            files = by_id["image-user-" + name][side]["files"]
            text = files[".devcontainer/Dockerfile"]
            images = {text.split("FROM ")[1].split()[0]: {"user": "node"}}
            args = files[".devcontainer/compose.yaml"]["services"]["app"]["build"].get("args")
            one = lc_one_value(text, images, args)
            assert (one is not None and one == lc_cli_user(text, images, args)) == taken, (name, side, one)
    print(f"Environment-lifecycle@v4 attack cases passed: {len(attacks['cases'])} cases, {len(states['states'])} engine states.")
lifecycle_v4_checks()
# harness-state@v2: schemas, plan and merge goldens, interface/ledger/catalog agreement, requirement and journey traceability.
import re as _re
import harness_state_reference as hsr
from spec_paths import HARNESS_STATE, LEDGER
def harness_state_checks():
    root = HARNESS_STATE
    iface = json.loads((root / "interfaces.json").read_text())
    sch = {p.name: json.loads(p.read_text()) for p in (root / "schemas").glob("*.schema.json")}
    assert set(sch) == {"harness-state.schema.json", "operation-result.schema.json", "managed-entries.schema.json", "merge-result.schema.json", "launch-decision.schema.json", "host-evidence.schema.json"}
    val = {}
    for name, schema in sch.items():
        Draft202012Validator.check_schema(schema)
        val[name] = Draft202012Validator(schema, format_checker=FormatChecker())
    n = 0
    def ok(name, value, valid=True):
        nonlocal n
        errs = list(val[name].iter_errors(value))
        assert bool(errs) != valid, (name, valid, [e.message for e in errs][:3], value)
        n += 1
    cat = json.loads((TOOL_CATALOG / "catalog/v1-05-features.json").read_text())
    feats = {f["id"]: f for f in cat["features"]}
    ids = [i["id"] for i in iface["harnesses"]["identities"]]
    assert ids == hsr.IDS == iface["harnesses"]["order"] and len(ids) == 12
    for ident in iface["harnesses"]["identities"]:
        if ident["kind"] == "host_only":
            assert ident["feature"] is None and ident["stateDirs"] == [] and ident["id"] in hsr.HOST_ONLY
            continue
        if ident.get("ownedFeature"):
            of = iface["ownedFeatures"]["ai/" + ident["id"]]
            newest = max((d for d in TOOL_CATALOG.parent.glob("v[0-9]*") if d.is_dir()), key=lambda d: int(d.name[1:]))
            newest_ids = set()
            for cf in (newest / "catalog").glob("*.json"):
                cdoc = json.loads(cf.read_text())
                newest_ids |= {f["id"] for f in cdoc.get("features", [])} if isinstance(cdoc, dict) else set()
            assert "ai/" + ident["id"] not in newest_ids, f"{newest.name} of tool-catalog now has the row: make the owned block informative (D18)"
            assert of["options"]["version"]["default"] == ident["pinnedVersion"] == hsr.PINS[ident["id"]] and of["options"]["version"]["enum"] == [ident["pinnedVersion"]]
            assert ident["binary"] in of["tool"]["commands"] and ident["stateDirs"] == hsr.STATE_DIRS[ident["id"]]
            assert of["requires"] == ["node/node"]
            engines = tuple(int(x) for x in of["tool"]["engines"].lstrip(">=").split("."))
            assert all(tuple(int(x) for x in v.split(".")) >= engines for v in feats["node/node"]["options"]["version"]["enum"]), "a node/node version is older than the engines range of pi"
            inst = of["installation"]
            assert "npm ci --ignore-scripts" in inst["command"] and "--before" not in inst["command"] and "lockfile" in inst
            assert of["tool"]["integrity"].startswith("sha512-")
            continue
        f = feats["ai/" + ident["id"]]
        opt = f["options"]["version"]
        assert opt["default"] == ident["pinnedVersion"] == hsr.PINS[ident["id"]] and opt["enum"] == [ident["pinnedVersion"]], ident["id"]
        assert ident["binary"] in f["tools"][0]["commands"], ident["id"]
        assert ident["stateDirs"] == hsr.STATE_DIRS[ident["id"]]
    assert "ai/mistral" not in feats
    assert set(iface["ownedFeatures"]) == {"note", "ai/pi", "workspace/runtime"}
    rt = iface["ownedFeatures"]["workspace/runtime"]
    assert rt["targets"] == feats["ai/claude"]["targets"] == iface["ownedFeatures"]["ai/pi"]["targets"] and rt["tool"]["commands"] == ["aibox-harness"]
    assert "-trimpath" in rt["tool"]["build"]["command"] and "SHA256SUMS" in rt["tool"]["shipping"] and rt["tool"]["provenance"] and rt["forbiddenMetadata"]
    forb = json.loads((TOOL_CATALOG / "interfaces.json").read_text())["forbiddenMetadata"]
    assert all(k in rt["forbiddenMetadata"] for k in ("mounts", "privileged", "lifecycle hook")) and "onCreateCommand" in forb
    assert any(k.endswith("workspace/runtime:1") for k in iface["example"]["features"]) or any("workspace/runtime:1" in k for k in iface["example"]["features"])
    reg_env = json.loads((SETTINGS_AND_LOGGING / "fixtures/registered-environment.json").read_text())
    reg_names = reg_env if isinstance(reg_env, list) else next(v for v in reg_env.values() if isinstance(v, list))
    assert "AIBOX_AGENT_HARNESS" in reg_names and "AIBOX_AGENT_HARNESS" in iface["launcher"]["launchSemantics"]["exec"]
    assert not [n for n in re.findall(r"AIBOX_[A-Z_]+", json.dumps(iface["launcher"]["launchSemantics"])) if n != "AIBOX_AGENT_HARNESS"]
    assert not (set(re.findall(r"AIBOX_[A-Z_]+", json.dumps(iface["launcher"]["testSeams"]["testExecutable"]))))
    hs_schema = sch["harness-state.schema.json"]
    codes = [f["code"] for f in iface["findings"]["static"]] + [f["code"] for f in iface["findings"]["probe"]]
    assert codes == hs_schema["properties"]["findings"]["items"]["properties"]["code"]["enum"] and codes[:len(hsr.FINDING_ORDER)] == hsr.FINDING_ORDER
    assert set(iface["selection"]["statuses"]) == set(hs_schema["properties"]["harnesses"]["items"]["properties"]["status"]["enum"])
    assert iface["authority"]["sensitiveKinds"] == hs_schema["properties"]["authority"]["properties"]["kinds"]["items"]["enum"] == hsr.SENSITIVE_KINDS
    assert sorted(iface["mcp"]["supported"]) == sorted(hsr.MCP_TARGETS) and sorted(iface["hooks"]["supported"]) == sorted(hsr.HOOK_TARGETS)
    emb = sch["operation-result.schema.json"]["$defs"]["inspect_workspace"]["properties"]["harnessState"]
    assert emb == {k: v for k, v in hs_schema.items() if k not in ("$schema", "$id", "title")}
    a = json.loads(json.dumps(sch["operation-result.schema.json"])); b = json.loads((CREDENTIAL_TRANSFER_V2 / "schemas/operation-result.schema.json").read_text())
    del a["$id"], a["title"], b["$id"], b["title"], a["$defs"]["inspect_workspace"]["properties"]["harnessState"]
    assert a == b, "result schema differs from credential-transfer@v2 beyond harnessState"
    result_schema = sch["operation-result.schema.json"]
    data_validator = Draft202012Validator({"$schema": result_schema["$schema"], "$ref": "#/$defs/inspect_workspace", "$defs": result_schema["$defs"]}, format_checker=FormatChecker())
    base_data = dict(state="unknown", resources=[], configuration=[], observedAt=t)
    assert not list(data_validator.iter_errors(base_data))
    plan = root / "fixtures/plan"
    cases = sorted(p.name[:-len(".devcontainer.json")] for p in plan.glob("*.devcontainer.json"))
    assert cases == sorted(iface["fixtures"]["plan"]["cases"])
    seen = set()
    for c in cases:
        doc = json.loads(ref.strip_jsonc((plan / f"{c}.devcontainer.json").read_text()))
        exp = json.loads((plan / f"{c}.expected.json").read_text())
        assert hsr.state(doc) == exp, c
        ok("harness-state.schema.json", exp)
        assert not list(data_validator.iter_errors(dict(base_data, harnessState=exp))), c
        seen |= {h["status"] for h in exp["harnesses"]}
    assert seen == set(iface["fixtures"]["plan"]["statusesCovered"])
    assert hsr.state({})["harnesses"] == [] and hsr.state({})["findings"] == []
    empty = hsr.state({})
    for bad in (dict(empty, extra=1), dict(empty, probed=True), dict(empty, panes=["cursor"]), dict(empty, panes=["claude", "claude"])):
        ok("harness-state.schema.json", bad, False)
    st = json.loads((plan / "ordered.expected.json").read_text())
    host = json.loads(json.dumps(st)); host["harnesses"][0]["kind"] = "host_only"; ok("harness-state.schema.json", host, False)
    ok("harness-state.schema.json", dict(st, harnesses=st["harnesses"] * 5), False)
    mroot = root / "fixtures/merge"
    mcases = json.loads((mroot / "cases.json").read_text())
    for p in mroot.glob("source-*.json"):
        ok("managed-entries.schema.json", json.loads(p.read_text()))
    ok("managed-entries.schema.json", {"schemaVersion": "aibox.managed-entries/v1", "owner": "aibox", "mcpServers": [{"name": "x", "command": "c", "env": {"A": "b"}}]}, False)
    ok("managed-entries.schema.json", {"schemaVersion": "aibox.managed-entries/v1", "owner": "aibox"}, False)
    assert {c["id"] for c in mcases} >= {"refuse-toml-unparseable", "refuse-toml-trailing-keys", "refuse-toml-subtable-outside", "refuse-duplicate-marker-groups", "refuse-duplicate-marker-flat", "mcp-codex-clash-quoted", "mcp-codex-clash-inline", "mcp-codex-clash-dotted", "mcp-codex-clash-comment", "mcp-codex-keys-inside", "mcp-claude-marker-name-mismatch", "hooks-cursor-member-added", "mcp-continue-removed", "mcp-pi-name-equivalence", "hooks-claude-event-changed"}
    assert set(iface["mcp"]["resultActions"]["refuseReasons"]) == set(hsr.REFUSE_REASONS)
    refuse_enum = set(sch["merge-result.schema.json"]["properties"]["files"]["items"]["properties"]["reason"]["enum"])
    assert set(hsr.REFUSE_REASONS) <= refuse_enum
    for c in mcases:
        src = json.loads((mroot / c["source"]).read_text())
        if c["harness"] == "continue":
            existing = {}
            for rel in (c["before"] or []):
                existing[rel.split("/")[-1][:-5]] = (mroot / rel).read_text()
            out, res = hsr.merge_perfile(existing, src)
            kept = sorted(f"{c['id']}/after/{k}.json" for k, v in out.items() if v is not None)
            assert sorted(c["after"] or []) == kept, c["id"]
            assert c["deleted"] == sorted(k for k, v in out.items() if v is None), c["id"]
            for rel in kept:
                assert (mroot / rel).read_text() == out[rel.split("/")[-1][:-5]], rel
        else:
            before = (mroot / c["before"]).read_text() if c["before"] else None
            fn = hsr.merge_mcp if c["kind"] == "mcp" else hsr.merge_hooks
            if c.get("refused"):
                try:
                    fn(c["harness"], before, src)
                except hsr.Refuse as e:
                    assert e.reason == c["refused"], (c["id"], e.reason)
                else:
                    raise AssertionError(c["id"] + " must be refused")
                assert c["after"] is None and c["results"] == []
                continue
            text, res = fn(c["harness"], before, src)
            if c["harness"] == "codex" and c["kind"] == "mcp":
                import tomllib as _tl
                _tl.loads(text)
            if c["after"] is None:
                assert text == (before or "") or not any(a in ("added", "updated", "removed") for _, a, _ in res), c["id"]
                assert not any(a in ("added", "updated", "removed") for _, a, _ in res), c["id"]
            else:
                assert (mroot / c["after"]).read_text() == text, c["id"]
        assert [(r["name"], r["action"], r["reason"]) for r in c["results"]] == res, c["id"]
        names = [r["name"] for r in c["results"]]
        assert names == sorted(names)
        files = [dict(harness=c["harness"], kind=c["kind"], path="x", format="json", action="updated", reason=None, entries=c["results"])]
        cnt = {k: sum(1 for r in c["results"] if r["action"] == k) for k in ("added", "updated", "unchanged", "removed", "skipped")}
        ok("merge-result.schema.json", dict(schemaVersion="aibox.harness-merge/v1", dryRun=False, owners=[src["owner"]], files=files, counts=dict(cnt, refused=0)))
    # path rules (B6, N7): built in a temporary directory
    import os as _os, tempfile as _tf
    pcases = json.loads((mroot / "path-cases.json").read_text())
    assert {p["refused"] for p in pcases} == {None, "path_escape", "not_regular_file"}
    for pc in pcases:
        with _tf.TemporaryDirectory() as td:
            for d in pc["dirs"]:
                _os.makedirs(_os.path.join(td, d), exist_ok=True)
            for f in pc["files"]:
                _os.makedirs(_os.path.dirname(_os.path.join(td, f)), exist_ok=True); open(_os.path.join(td, f), "w").write("{}")
            for ln in pc["links"]:
                _os.makedirs(_os.path.dirname(_os.path.join(td, ln["path"])), exist_ok=True)
                _os.symlink(_os.path.relpath(_os.path.join(td, ln["to"]), _os.path.dirname(_os.path.join(td, ln["path"]))), _os.path.join(td, ln["path"]))
            def run():
                hsr.check_project(_os.path.join(td, pc["project"]), _os.path.join(td, pc["home"]))
                hsr.check_target(_os.path.join(td, pc["project"]), pc["target"])
            try:
                hsr.check_project(_os.path.join(td, pc["project"]), "")
            except hsr.Refuse as e:
                assert e.reason == "path_escape"
            else:
                raise AssertionError("an empty HOME must refuse")
            try:
                hsr.check_project(_os.path.join(td, "work"), _os.path.join(td, "elsewhere"), _os.path.join(td, "work", "inner"))
            except hsr.Refuse as e:
                assert e.reason == "path_escape"
            else:
                raise AssertionError("the passwd home must be checked too")
            if pc["refused"]:
                try:
                    run()
                except hsr.Refuse as e:
                    assert e.reason == pc["refused"], (pc["id"], e.reason)
                else:
                    raise AssertionError(pc["id"])
            else:
                run()
    ok("merge-result.schema.json", {"schemaVersion": "aibox.harness-merge/v1", "dryRun": False, "owners": [], "files": [], "counts": {"added": 0}}, False)
    launch = dict(schemaVersion="aibox.harness-launch/v1", harness="claude", decision="exec", reason="launched", argv=["/usr/local/bin/claude"], warning=None, environmentAdded=["AIBOX_AGENT_HARNESS"])
    ok("launch-decision.schema.json", launch)
    ok("launch-decision.schema.json", dict(launch, decision="shell_fallback"), False)
    ok("launch-decision.schema.json", dict(launch, decision="shell_fallback", reason="binary_missing", argv=[], warning="aibox-harness: binary_missing harness=claude not found", environmentAdded=[]))
    ok("launch-decision.schema.json", dict(launch, harness=None, decision="shell_fallback", reason="no_selection", argv=[], warning="aibox-harness: no_selection no harness selected", environmentAdded=[]))
    ev = dict(schemaVersion="aibox.harness-evidence/v1", run=dict(commit="0" * 40, target="linux/amd64+docker", engineKind="docker", engineVersion="27.0.1", rootless=False, devcontainerCliVersion="0.89.0", hostUid=1000, containerUid=1000),
              journeys=[dict(id="J-HS-10", result="pass", checks=[dict(id="pinned_version_ok", ok=True, count=3)])], scan=[dict(location="home_volume", scanned=True, matches=3)], cleanup=dict(containersRemoved=1, imagesRemoved=1, volumesRemoved=1, homeVolumeRetainedUntilCleanup=True))
    ok("host-evidence.schema.json", ev)
    ok("host-evidence.schema.json", dict(ev, extra=1), False)
    ledger_ids = {r["id"] for r in json.loads((LEDGER / "configuration.json").read_text())}
    groups = iface["v0Mapping"]["rowGroups"]
    allrows = [r for g in groups.values() for r in g["rows"]]
    assert len(allrows) == len(set(allrows)) and set(allrows) <= ledger_ids
    must = {i for i in ledger_ids if _re.match(r"CFG:ai\.harness|CFG:ai\.providers|CFG:ai\.model_providers|CFG:apply\..*harness|CFG:(ai\.|local\.)?mcp\.servers\[\]|CFG:ai\.execution|CFG:(ai\.|local\.)?mcp\.permissions", i)}
    assert must <= set(allrows), sorted(must - set(allrows))
    req = (root / "requirements.md").read_text(); jr = (root / "journeys.md").read_text()
    req_ids = _re.findall(r"^\| (HS-\d{3}) \|", req, _re.M)
    assert len(req_ids) == len(set(req_ids)) >= 90
    jr_ids = _re.findall(r"^\| (J-HS-\d{2}) \|", jr, _re.M)
    assert len(jr_ids) == len(set(jr_ids))
    def expand(text):
        out = set()
        for m in _re.finditer(r"HS-(\d{3})(?: to HS-(\d{3}))?", text):
            a_ = int(m.group(1)); b_ = int(m.group(2) or a_)
            out |= {f"HS-{k:03d}" for k in range(a_, b_ + 1)}
        return out
    for line in jr.splitlines():
        if line.startswith("| J-HS-"):
            assert expand(line.split("|")[3]) <= set(req_ids), line[:40]
    for line in req.splitlines():
        m = _re.match(r"^\| (HS-\d{3}) \|", line)
        if m:
            refs = set(_re.findall(r"J-HS-\d{2}", line.split("|")[-2]))
            assert refs <= set(jr_ids), m.group(1)
    assert '"specs":["harness-state@v2"]' in ROADMAP.read_text()
    print(f"Harness-state@v2 contracts passed: {len(req_ids)} requirements, {len(jr_ids)} journeys, {len(cases)} plan goldens, {len(mcases)} merge cases, {n} schema checks.")
harness_state_checks()
import operator_interface_checks; operator_interface_checks.run()
from spec_paths import OPERATOR_INTERFACE_V2 as _oi2; operator_interface_checks.run(_oi2, True)
from spec_paths import OPERATOR_INTERFACE_V3 as _oi3; operator_interface_checks.run(_oi3, True)
from spec_paths import OPERATOR_INTERFACE_V4 as _oi4; operator_interface_checks.run(_oi4, True)
from spec_paths import OPERATOR_INTERFACE_V5 as _oi5; operator_interface_checks.run(_oi5, True)
from spec_paths import OPERATOR_INTERFACE_V6 as _oi6; operator_interface_checks.run(_oi6, True)
from spec_paths import OPERATOR_INTERFACE_V7 as _oi7; operator_interface_checks.run(_oi7, True)
import target_handover_checks; target_handover_checks.run()
from spec_paths import SETTINGS_AND_LOGGING_V2 as _sl2  # v2 is v1 with two registered names (its CHANGES.md)
_r1, _r2 = (json.loads((r / "fixtures/registered-environment.json").read_text())["names"] for r in (SETTINGS_AND_LOGGING, _sl2))
assert _r2 == sorted(_r2) and set(_r2) - set(_r1) == {"AIBOX_FZF_BASE", "AIBOX_THEME_"} and set(_r1) < set(_r2), "registered names of settings-and-logging@v2"
for _f in ("interfaces.json", *(f"schemas/{p.name}" for p in (SETTINGS_AND_LOGGING / "schemas").glob("*.json"))):
    assert (SETTINGS_AND_LOGGING / _f).read_text().replace("settings-and-logging/v1", "settings-and-logging/v2") == (_sl2 / _f).read_text(), _f
import terminal_workspace_checks; terminal_workspace_checks.run()
from spec_paths import TERMINAL_WORKSPACE_V2 as _tw2; terminal_workspace_checks.run(_tw2)
from spec_paths import TERMINAL_WORKSPACE_V3 as _tw3; terminal_workspace_checks.run(_tw3)
import workspace_review_checks; workspace_review_checks.run()
from spec_paths import WORKSPACE_REVIEW_V2 as _wr2; workspace_review_checks.run(_wr2)
from spec_paths import WORKSPACE_REVIEW_V3 as _wr3; workspace_review_checks.run(_wr3)
from spec_paths import REPO as _repo  # architecture@v1 (draft): the live catalogue agrees with the schema that the specification owns
_cs = json.loads((_repo / "docs/specs/architecture/v1/schemas/catalog.schema.json").read_text())
Draft202012Validator.check_schema(_cs)
_cv = Draft202012Validator(_cs)
_cat = json.loads((_repo / "docs/architecture/catalog.json").read_text())
_cv.validate(_cat)
_bad = copy.deepcopy(_cat); _bad["packages"][0]["role"] = 7
assert list(_cv.iter_errors(_bad)), "catalogue schema accepts a numeric role"
_bad = copy.deepcopy(_cat); _bad["executables"][0]["network"] = [{"package": "net/http"}]
assert list(_cv.iter_errors(_bad)), "catalogue schema accepts a network entry without allowedBy"
import subprocess, sys  # architecture@v1 (draft): the checker of the architecture contract, standard library only
from spec_paths import SCRIPTS as _scripts
for _args in ([], ["--self-test"]):
    subprocess.run([sys.executable, str(_scripts / "check-architecture.py"), "--quiet", *_args], check=True)
subprocess.run([sys.executable, str(_scripts / "check-v0-migration-fixtures.py")], check=True)  # v0-migration@v2 (draft): schemas, v0 mapping, fixtures, interruption and rollback model
print(f"Draft 2020-12 validation passed: {len(schemas)} schemas, {count} contract fixtures.")
print(f"Native starter contracts passed: {template_checks} Template metadata and rendered example fixtures.")
