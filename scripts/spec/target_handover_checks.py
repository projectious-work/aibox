"""Contract checks of target-handover@v1 and of the versions that name its operation and command."""
import hashlib, json, re, tomllib
from jsonschema import Draft202012Validator
from spec_paths import OPERATION_CORE_V2, OPERATION_CORE_V3, OPERATOR_INTERFACE_V6, OPERATOR_INTERFACE_V7, SETTINGS_AND_LOGGING_V2, TARGET_HANDOVER

OPERATION = "verify_target"


def load(path):
    return json.loads(path.read_text())


def frozen(root):
    """The manifest of a frozen version lists every file with its digest; a draft has none."""
    manifest = root / "FREEZE.sha256"
    if tomllib.loads((root / "SPEC.toml").read_text())["status"] != "frozen":
        assert not manifest.exists(), root
        return
    listed = {name: digest for digest, name in (line.split("  ", 1) for line in manifest.read_text().splitlines())}
    files = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file() and p != manifest}
    assert listed == files, manifest


def version_text(path, slug, old, new):
    """The text of a file of the new version as the old one would write it."""
    return path.read_text().replace(f"{slug}/{new}", f"{slug}/{old}").replace(f"{slug}@{new}", f"{slug}@{old}")


def same_files(old, new, changed, added=()):
    """Apart from the changed files, the new version is the old one under another name."""
    names = lambda root: {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and p.name != "FREEZE.sha256"}
    assert names(new) == names(old) | set(added), names(new) ^ names(old)
    for name in names(old) - set(changed):
        assert version_text(new / name, new.parent.name, old.name, new.name) == (old / name).read_text(), new / name


def differences(old, new, path=""):
    """The paths of all members that differ; an added end of a list is path[+]."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {d for k in old.keys() | new.keys() for d in (differences(old[k], new[k], f"{path}.{k}") if k in old and k in new else {f"{path}.{k}"})}
    if isinstance(old, list) and isinstance(new, list) and new[: len(old)] == old:
        return {path + "[+]"} if new != old else set()
    return set() if old == new else {path}


def changed_rows(old, new, pattern):
    rows = lambda text: dict(re.findall(pattern, text, re.M | re.S))
    a, b = rows(old), rows(new)
    assert a.keys() == b.keys()
    return {name for name in a if a[name] != b[name]}


def core(schema):
    """operation-core@v3 is version 2 plus the operation: without the additions, both are equal."""
    old, new = OPERATION_CORE_V2, OPERATION_CORE_V3
    same_files(old, new, {"SPEC.toml", "CHANGES.md", "overview.md", "requirements.md", "interfaces.json",
                          *(f"schemas/operation-{n}.schema.json" for n in ("request", "result", "record"))})
    text = lambda p: json.loads(version_text(p, "operation-core", "v2", "v3"))
    request, record, result = (text(new / f"schemas/operation-{n}.schema.json") for n in ("request", "record", "result"))
    path = {"type": "string", "pattern": "^/", "maxLength": 4096}
    assert request["oneOf"].pop() == {
        "type": "object", "additionalProperties": False,
        "properties": {"schemaVersion": {"const": "aibox.operation-request/v1"}, "operation": {"const": OPERATION},
                       "requestId": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"},
                       "projectRoot": path, "directory": path, "targetPolicy": path},
        "required": ["schemaVersion", "operation", "requestId", "projectRoot", "directory", "targetPolicy"]}
    record["properties"]["operation"]["enum"].remove(OPERATION)
    result["properties"]["operation"]["enum"].remove(OPERATION)
    assert result["allOf"].pop() == {"if": {"properties": {"operation": {"const": OPERATION}}}, "then": {"properties": {"data": {"$ref": "#/$defs/" + OPERATION}}}}
    moved = lambda o: json.loads(re.sub(r"#/\$defs/(\w+)", r"#/$defs/verify_target_\1", json.dumps(o)))
    assert result["$defs"].pop(OPERATION) == moved(schema["properties"]["data"])
    for name, body in schema["$defs"].items():
        assert result["$defs"].pop(OPERATION + "_" + name) == moved(body), name
    for name, got in (("request", request), ("record", record), ("result", result)):
        assert got == load(old / f"schemas/operation-{name}.schema.json"), name
    a, b = load(old / "interfaces.json"), load(new / "interfaces.json")
    assert differences(a, b) == {".catalogVersion", ".precedence", ".operations[+]", f".requests.{OPERATION}"}
    assert b["operations"][-1] == OPERATION and b["requests"][OPERATION] == {"required": ["directory", "targetPolicy"], "optional": []}
    assert changed_rows((old / "requirements.md").read_text(), (new / "requirements.md").read_text(), r"^\| (OPC-\d{3}) \|([^\n]*)$") == {"OPC-032"}


def interface(catalog):
    """operator-interface@v7 is version 6 plus the command."""
    old, new = OPERATOR_INTERFACE_V6, OPERATOR_INTERFACE_V7
    same_files(old, new, {"SPEC.toml", "CHANGES.md", "overview.md", "requirements.md", "interfaces.json", "journeys.md", "fixtures/cli/grammar.json"})
    a, b = load(old / "interfaces.json"), json.loads(version_text(new / "interfaces.json", "operator-interface", "v6", "v7"))
    assert differences(a, b) - {".status"} == {
        ".precedence", ".cliOnlyOperations", ".baseline.frozen[+]", ".baseline.supersedesVersion", ".baseline.relation.architecture@v1",
        ".architecture.rules", ".contexts.local", ".timeouts.classes.read[+]", ".cli.commands", ".cli.endOfOptions", ".logging.reused"}
    assert b["timeouts"]["classes"]["read"][-1] == OPERATION
    command, commands = catalog["command"], b["cli"]["commands"]
    entry = commands.pop(next(i for i, c in enumerate(commands) if c["name"] == command["name"]))
    assert commands == a["cli"]["commands"]
    assert (entry["operation"], entry["class"], entry["contexts"], entry["positional"]) == (OPERATION, "read", ["local"], command["positional"])
    assert entry["selectors"] == command["selectors"] and [f.split(" (")[0] for f in entry["flags"]] == command["required"]
    flags = {f["flag"] for f in b["cli"]["selectorFlags"]} | {"--context"}
    assert set(re.findall(r"--[a-z-]+", entry["rejects"][0])) == flags - set(command["selectors"])
    assert command["commonFlags"] == [f["flag"] for f in b["cli"]["commonFlags"]]
    only, operation = b["cliOnlyOperations"], catalog["operation"]
    assert len(only) == 1 and [only[0][k] for k in ("operation", "class", "contexts", "useCase", "cli", "mcp")] == [operation[k] for k in ("name", "class", "contexts", "useCase", "cli", "mcp")]
    assert OPERATION not in json.dumps([b["registry"], b["operations"]])
    before, after = load(old / "fixtures/cli/grammar.json"), load(new / "fixtures/cli/grammar.json")
    help_ = next(c for c in after if c["id"] == "g03-help")["expect"]["stdoutContains"]
    assert help_.pop() == "aibox target verify" and after[: len(before)] == before
    for case in after[len(before):]:
        assert case["expect"]["exit"] == (0 if "--help" in case["argv"] else 2) and any("target" in arg for arg in case["argv"]), case["id"]
        assert case["expect"].get("reason") == "usage_error" or case["id"] in ("g49-target-verify-help", "g50-target-verify-end-of-options"), case["id"]
    texts = [(root / "requirements.md").read_text() for root in (old, new)]
    assert changed_rows(*texts, r"^\| (OI-\d{3}) \|([^\n]*)$") == {"OI-001", "OI-009", "OI-211", "OI-250"}
    texts = [(old / "journeys.md").read_text(), version_text(new / "journeys.md", "operator-interface", "v6", "v7")]
    assert changed_rows(*texts, r"^### (J-OI-\d{2}):(.*?)(?=^### |\Z)") == {"J-OI-03", "J-OI-08"}


def exit_code(outcome, category):
    """exitCodes.order of operation-core for the outcomes of this operation."""
    return {"timed_out": 124, "cancelled": 130}.get(outcome) or {"invalid_input": 2, "denied": 3, "missing_dependency": 4, "incompatible": 4}.get(category, 5)


def catalog_checks(catalog, schema, requirements):
    """The catalogue, the result schema and the contract of ainfra say the same."""
    vendored = TARGET_HANDOVER / catalog["producer"]["directory"]
    producer = tomllib.loads((vendored / "interfaces.toml").read_text())
    assert schema["$id"].endswith("/docs/specs/target-handover/v1/schemas/verify-target-result.schema.json")
    errors = {**catalog["errors"], **catalog["commonErrors"]}
    rules = {}
    for rule in schema["allOf"]:
        condition = rule["if"].get("properties", {}).get("error")
        if condition:
            then = rule["then"]["properties"]
            rules[condition["properties"]["code"]["const"]] = {"outcome": then["outcome"]["const"], **{k: v["const"] for k, v in then["error"]["properties"].items()}}
    assert rules == {code: {k: e[k] for k in ("outcome", "category", "nextAction", "retryable")} for code, e in errors.items()}
    assert set(schema["properties"]["error"]["properties"]["code"]["enum"]) == set(errors)
    for code, e in errors.items():
        assert e["exit"] == exit_code(e["outcome"], e["category"]), code
    known = {d["code"] for d in producer["diagnostic"]}
    codes = {e["producerCode"]: code for code, e in catalog["errors"].items()}
    assert set(codes) <= known and len(codes) == len(catalog["errors"])
    assert [c["order"] for c in catalog["checks"]] == list(range(1, len(catalog["checks"]) + 1))
    for check in catalog["checks"]:
        assert check["code"] in catalog["errors"] and set(check["requirements"]) <= set(requirements), check
    assert {c["code"] for c in catalog["checks"]} == set(catalog["errors"])
    assert [(f["name"], f["schema"].removeprefix("fixtures/ainfra/"), f["required"]) for f in catalog["files"]] == [(f["name"], f["schema"], f["required"]) for f in producer["file"]]
    assert catalog["inputDigest"] == [f["name"] for f in catalog["files"]] + ["policy"]
    schemas = {p.name.removesuffix(".schema.json"): load(p) for p in (vendored / "schemas").glob("*.json")}
    offered = json.dumps(schemas["standard-output"])
    for row in catalog["access"]:
        for word in (row["protocol"], *row["capabilities"], *row["credentials"], *row["trust"]):
            assert json.dumps(word) in offered, word
    for shape in catalog["secretShapes"]["additional"] + catalog["secretShapes"]["notAfterLetterOrDigit"]:
        re.compile(shape)
    assert set(catalog["secretShapes"]["notAfterLetterOrDigit"]) <= set(load(SETTINGS_AND_LOGGING_V2 / "interfaces.json")["redaction"]["secretShapes"])
    # Every case names existing files and an expectation that this contract maps; every fixture fits its schema or does not.
    for case in producer["case"]:
        directory = vendored / ("examples/handover" if case["handover"] == "examples" else f"fixtures/handover/{case['handover']}")
        assert directory.is_dir() and (vendored / f"fixtures/policies/{case['policy']}.yaml").is_file(), case
        assert case["expect"] in ("signed", "unsigned") or case["expect"] in codes, case
    valid = lambda name, document: Draft202012Validator(schemas[name]).is_valid(document)
    for directory in [vendored / "examples/handover", *(vendored / "fixtures/handover").iterdir()]:
        for file in producer["file"]:
            if (directory / file["name"]).exists():
                assert valid(file["schema"].split("/")[-1].removesuffix(".schema.json"), load(directory / file["name"])), directory
            else:
                assert not file["required"], directory
    for path in (vendored / "fixtures/refused").glob("*.json"):
        assert valid("standard-output", load(path)), path
    # result-without-targets and version 1 are refused by TH-023, the others by the schema.
    refused = [p.name for p in (vendored / "fixtures/invalid").glob("result-*.json") if valid("standard-output", load(p)) and "targets" in load(p)]
    assert not refused, refused


def run():
    catalog = load(TARGET_HANDOVER / "interfaces.json")
    schema = load(TARGET_HANDOVER / "schemas/verify-target-result.schema.json")
    Draft202012Validator.check_schema(schema)
    core(schema)
    interface(catalog)
    # The vendored files of ainfra are complete and unchanged.
    vendored = TARGET_HANDOVER / catalog["producer"]["directory"]
    sums = {name.strip(): digest for digest, name in (line.split("  ", 1) for line in (TARGET_HANDOVER / catalog["producer"]["manifest"]).read_text().splitlines())}
    files = {str(p.relative_to(vendored)): p for p in vendored.rglob("*") if p.is_file() and p.name != "AINFRA-FREEZE.sha256"}
    assert set(sums) - set(files) == set(catalog["producer"]["leftOut"]), sorted(set(sums) - set(files))
    for name, path in files.items():
        assert sums[name] == hashlib.sha256(path.read_bytes()).hexdigest(), path
    # Every requirement names the journeys that cover it, and the reverse.
    requirements = dict(re.findall(r"^\| (TH-\d{3}) \|.*\| ([^|]+) \|$", (TARGET_HANDOVER / "requirements.md").read_text(), re.M))
    covers = {}
    for journey, text in re.findall(r"^\| (J-TH-\d{2}) \|.*\| ([^|]+) \|$", (TARGET_HANDOVER / "journeys.md").read_text(), re.M):
        covers[journey] = {f"TH-{n:03d}" for first, last in re.findall(r"TH-(\d{3})(?: to TH-(\d{3}))?", text) for n in range(int(first), int(last or first) + 1)} & set(requirements)
    for name, journeys in requirements.items():
        assert {j for j, ids in covers.items() if name in ids} == set(re.findall(r"J-TH-\d{2}", journeys)), name
    catalog_checks(catalog, schema, requirements)
    for root in (TARGET_HANDOVER, OPERATION_CORE_V3, OPERATOR_INTERFACE_V7):
        frozen(root)
    print(f"Target-handover@v1 contracts passed: {len(requirements)} requirements, {len(covers)} journeys, {len(files)} files of ainfra.")
