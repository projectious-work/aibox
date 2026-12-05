# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Validate the real JSON Schema vocabulary and regression fixtures offline after install."""
import copy
import json
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from spec_paths import CREDENTIAL_TRANSFER, CREDENTIAL_TRANSFER_V2, ENVIRONMENT_LIFECYCLE, OPERATION_CORE, SETTINGS_AND_LOGGING, EXAMPLES, NATIVE_STARTERS, ROADMAP, ROADMAP_SCHEMA, TEMPLATES, TOOL_CATALOG, WORKSPACE_CUSTOMIZATION

schemas = {p.name: json.loads(p.read_text()) for p in [*OPERATION_CORE.glob("schemas/*.schema.json"), SETTINGS_AND_LOGGING / "schemas/log-event.schema.json", SETTINGS_AND_LOGGING / "schemas/process-settings.schema.json", *TOOL_CATALOG.glob("schemas/*.schema.json"), *WORKSPACE_CUSTOMIZATION.glob("schemas/*.schema.json"), ROADMAP_SCHEMA]}
CT_VERSIONS = {"v1": CREDENTIAL_TRANSFER, "v2": CREDENTIAL_TRANSFER_V2}
for tag, root in CT_VERSIONS.items():
    schemas.update({f"credential-delivery.{tag}.schema.json": json.loads((root / "schemas/credential-delivery.schema.json").read_text()), f"credential-transfer-result.{tag}.schema.json": json.loads((root / "schemas/operation-result.schema.json").read_text())})
LC_NAMES = {"lc-result": "operation-result", "lc-record": "operation-record", "lc-scenario": "fake-scenario", "lc-evidence": "host-evidence", "lc-request": "operation-request", "lc-policy": "operator-policy"}
for key, fname in LC_NAMES.items():
    schemas[f"{key}.schema.json"] = json.loads((ENVIRONMENT_LIFECYCLE / f"schemas/{fname}.schema.json").read_text())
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
missing_completion_commit["groups"][0]["phases"][2].pop("implementationCommit")
check("roadmap.schema.json", missing_completion_commit, False)
missing_completion_evidence = copy.deepcopy(roadmap)
missing_completion_evidence["groups"][0]["phases"][2].pop("evidence")
check("roadmap.schema.json", missing_completion_evidence, False)
released_without_release = copy.deepcopy(roadmap)
released_without_release["groups"][0]["phases"][2]["status"] = "released"
check("roadmap.schema.json", released_without_release, False)
former_status = copy.deepcopy(roadmap)
former_status["groups"][0]["phases"][2]["status"] = "shipped"
check("roadmap.schema.json", former_status, False)
released_done = copy.deepcopy(released_without_release)
released_done["groups"][0]["phases"][2]["release"] = "v1.0.0-alpha.1"
check("roadmap.schema.json", released_done)
missing_completion_note = copy.deepcopy(roadmap)
missing_completion_note["groups"][0]["phases"][2].pop("devNote")
check("roadmap.schema.json", missing_completion_note, False)
legacy_completion = copy.deepcopy(roadmap)
legacy_completion["groups"][0]["phases"][2]["implementationStatus"] = "done"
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
        assert example.get("features") == native_features["selected"], "customized: native Feature selection drift"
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
assert (TEMPLATES.parent.parent / starters["customizationSchema"]["path"]).is_file()
assert (TEMPLATES.parent.parent / starters["devcontainerCli"]["archive"]).is_file()
for name in starters["templates"]["ids"]:
    for relative in starters["templates"]["files"]:
        assert (TEMPLATES / name / relative).is_file(), f"{name}: {relative}"

# credential-transfer@v1 and @v2: credentialDelivery schema, the result schema that embeds it, goldens.
import re
import credential_delivery_reference as ref
def credential_transfer_checks(tag, CT_ROOT):
    global golden
    DELIVERY, RESULT = f"credential-delivery.{tag}.schema.json", f"credential-transfer-result.{tag}.schema.json"
    ct = CT_ROOT / "fixtures"
    def golden_check(source, expected_path, text=None):
        global golden
        doc = json.loads(ref.strip_jsonc(text if text is not None else source.read_text()))
        produced, truncated = ref.classify(doc)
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
            produced, _ = ref.classify(case["definition"])
            assert produced == case["expected"], f"wrong-types case differs: {case['name']}"
            check(DELIVERY, produced)
            golden += 1
        # fuzz-style: the reference returns a result, and a schema-valid one, for wrong-typed values of every scope member
        scalars = [None, True, False, 0, 1.5, "", "x", "type=bind,source=/etc,target=/x", [], {}, [None], [[]], [{}], [5], {"a": None}, {"a": []}, {"a": 5},
                   [{"type": 5, "source": [], "target": {}}], [{"type": "bind", "source": None, "target": ["/w", "src=/e"]}]]
        members = ["mounts", "workspaceMount", "containerEnv", "remoteEnv", "runArgs", "privileged", "capAdd", "securityOpt", "initializeCommand", "dockerComposeFile", "features", "build"]
        for member in members:
            for value in scalars:
                produced, _ = ref.classify({member: value})
                assert isinstance(produced, list), (member, value)
                check(DELIVERY, produced)
                golden += 1
        for sub in ("args", "options"):
            for value in scalars:
                check(DELIVERY, ref.classify({"build": {sub: value}})[0])
        for value in scalars:
            check(DELIVERY, ref.classify({"features": {"f": value}})[0])
            check(DELIVERY, ref.classify(value if isinstance(value, dict) else {"x": value})[0])
        assert ref.classify([1, 2])[0] == [] and ref.classify("x")[0] == []
    print(f"Credential-transfer@{tag} contracts passed: {golden} golden and schema checks so far, interface/schema agreement.")
    return golden
golden = 0
for tag, root in CT_VERSIONS.items():
    credential_transfer_checks(tag, root)

# environment-lifecycle@v1: schemas, fixtures, interface/schema agreement.
def lifecycle_checks():
    global count
    root = ENVIRONMENT_LIFECYCLE
    load = lambda rel: json.loads((root / rel).read_text())
    idx = load("fixtures/INDEX.json")
    spec = load("interfaces.json")
    for rel in idx["valid"]["results"]:
        check("lc-result.schema.json", load(rel))
    for rel in idx["valid"]["invalidResults"]:
        check("lc-result.schema.json", load(rel), False)
    for rel in idx["valid"]["scenarios"]:
        sc = load(rel)
        check("lc-scenario.schema.json", sc)
        for st in sc["steps"]:
            assert (root / "fixtures" / st["expect"]["result"]).is_file(), (rel, st["expect"]["result"])
    for rel in idx["valid"]["records"]:
        check("lc-record.schema.json", load(rel))
    for rel in idx["valid"]["evidence"]:
        check("lc-evidence.schema.json", load(rel))
    for rel in idx["valid"]["invalidEvidence"]:
        check("lc-evidence.schema.json", load(rel), False)
    for case in load("fixtures/policy/invalid.json"):
        if case["rule"] == "schema":
            check("lc-policy.schema.json", case["document"], False)
        else:
            check("lc-policy.schema.json", case["document"])
    check("lc-policy.schema.json", load("fixtures/policy/operator-policy.valid.json"))
    check("lc-policy.schema.json", load("fixtures/policy/operator-policy.grants.json"))
    check("operator-policy.schema.json", load("fixtures/policy/operator-policy.valid.json"))
    for rel in idx["valid"]["requests"]:
        check("lc-request.schema.json", load(rel))
        check("operation-request.schema.json", load(rel), "purge" not in rel)
    for rel in idx["valid"]["invalidRequests"]:
        check("lc-request.schema.json", load(rel), False)
    # interface/schema agreement
    result = schemas["lc-result.schema.json"]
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
    print(f"Environment-lifecycle@v1 contracts passed: {len(ids)} requirements, {len(jids)} journeys, {len(idx['files'])} fixture files.")
lifecycle_checks()
print(f"Draft 2020-12 validation passed: {len(schemas)} schemas, {count} contract fixtures.")
print(f"Native starter contracts passed: {template_checks} Template metadata and rendered example fixtures.")
