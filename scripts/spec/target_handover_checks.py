"""Contract checks of target-handover@v1 and of the versions that name its operation and command."""
import hashlib, json, re, tomllib
from jsonschema import Draft202012Validator
from spec_paths import OPERATION_CORE_V2, OPERATION_CORE_V3, OPERATOR_INTERFACE_V7, TARGET_HANDOVER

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


def core():
    """operation-core@v3 is version 2 plus the operation: without the additions, both are equal."""
    result_schema = load(TARGET_HANDOVER / "schemas/verify-target-result.schema.json")
    moved = lambda o: json.loads(re.sub(r"#/\$defs/(\w+)", r"#/$defs/verify_target_\1", json.dumps(o)))
    for new in sorted((OPERATION_CORE_V3 / "schemas").glob("*.json")):
        got = json.loads(new.read_text().replace("spec/operation-core/v3/", "spec/operation-core/v2/"))
        Draft202012Validator.check_schema(got)
        if new.name == "operation-request.schema.json":
            branch = got["oneOf"].pop()
            assert branch["properties"]["operation"] == {"const": OPERATION}
            assert set(branch["required"]) == set(branch["properties"]) == {"schemaVersion", "operation", "requestId", "projectRoot", "directory", "targetPolicy"}
        elif new.name == "operation-record.schema.json":
            got["properties"]["operation"]["enum"].remove(OPERATION)
        elif new.name == "operation-result.schema.json":
            got["properties"]["operation"]["enum"].remove(OPERATION)
            assert got["allOf"].pop() == {"if": {"properties": {"operation": {"const": OPERATION}}}, "then": {"properties": {"data": {"$ref": "#/$defs/" + OPERATION}}}}
            assert got["$defs"].pop(OPERATION) == moved(result_schema["properties"]["data"])
            for name, body in result_schema["$defs"].items():
                assert got["$defs"].pop(OPERATION + "_" + name) == moved(body), name
        assert got == load(OPERATION_CORE_V2 / "schemas" / new.name), new.name
    got, want = load(OPERATION_CORE_V3 / "interfaces.json"), load(OPERATION_CORE_V2 / "interfaces.json")
    assert got["operations"].pop() == OPERATION and got["requests"].pop(OPERATION) == {"required": ["directory", "targetPolicy"], "optional": []}
    got["catalogVersion"] = want["catalogVersion"]
    assert got == want
    assert (OPERATION_CORE_V3 / "requirements.md").read_bytes() == (OPERATION_CORE_V2 / "requirements.md").read_bytes()


def run():
    catalog = load(TARGET_HANDOVER / "interfaces.json")
    schema = load(TARGET_HANDOVER / "schemas/verify-target-result.schema.json")
    Draft202012Validator.check_schema(schema)
    core()
    # The command of operator-interface@v7 is the one of target-handover@v1, and no context has a tool for it.
    interface, command = load(OPERATOR_INTERFACE_V7 / "interfaces.json"), catalog["command"]
    entry = next(c for c in interface["cli"]["commands"] if c["name"] == command["name"])
    assert entry["operation"] == catalog["operation"]["name"] == OPERATION and entry["positional"] == command["positional"]
    assert entry["selectors"] == command["selectors"] and [f.split(" (")[0] for f in entry["flags"]] == command["required"]
    assert command["commonFlags"] == [f["flag"] for f in interface["cli"]["commonFlags"]]
    assert [o["operation"] for o in interface["cliOnlyOperations"]] == [OPERATION] and OPERATION not in json.dumps(interface["registry"])
    # Vendored files of ainfra are unchanged.
    vendored = TARGET_HANDOVER / catalog["producer"]["directory"]
    sums = {name.strip(): digest for digest, name in (line.split("  ", 1) for line in (TARGET_HANDOVER / catalog["producer"]["manifest"]).read_text().splitlines())}
    files = [p for p in vendored.rglob("*") if p.is_file() and p.name != "AINFRA-FREEZE.sha256"]
    for path in files:
        assert sums[str(path.relative_to(vendored))] == hashlib.sha256(path.read_bytes()).hexdigest(), path
    # Every requirement names a journey that covers it, and the reverse.
    requirements = dict(re.findall(r"^\| (TH-\d{3}) \|.*\| ([^|]+) \|$", (TARGET_HANDOVER / "requirements.md").read_text(), re.M))
    covers = {}
    for journey, text in re.findall(r"^\| (J-TH-\d{2}) \|.*\| ([^|]+) \|$", (TARGET_HANDOVER / "journeys.md").read_text(), re.M):
        covers[journey] = {f"TH-{n:03d}" for first, last in re.findall(r"TH-(\d{3})(?: to TH-(\d{3}))?", text) for n in range(int(first), int(last or first) + 1)} & set(requirements)
    for name, journeys in requirements.items():
        assert {j for j, ids in covers.items() if name in ids} == set(re.findall(r"J-TH-\d{2}", journeys)), name
    for root in (TARGET_HANDOVER, OPERATION_CORE_V3, OPERATOR_INTERFACE_V7):
        frozen(root)
    print(f"Target-handover@v1 contracts passed: {len(requirements)} requirements, {len(covers)} journeys, {len(files)} files of ainfra.")
