#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Check the contract of audio-bridge (J-AU-01): schemas, fixtures, goldens, plans and traceability.

Usage: check-audio-fixtures.py [v1|v2]   (default: both versions)

* every schema is Draft 2020-12 with the $id of this version;
* every fixture of fixtures/INDEX.json validates (valid) or is rejected (invalid);
* declaration and diagnostics goldens equal audio_bridge_reference.py;
* host plans keep their invariants (undo coverage, ACL contents, no forbidden member);
* requirements and journeys cite each other, v0Disposition cites existing requirements;
* INDEX.json lists exactly the files under fixtures/.
Exits non-zero on any difference.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import AUDIO_BRIDGE, AUDIO_BRIDGE_V2
import audio_bridge_reference as ref

if len(sys.argv) < 2:
    sys.exit(max(subprocess.run([sys.executable, __file__, v]).returncode for v in ("v1", "v2")))
VERSION = sys.argv[1]
ROOT = {"v1": AUDIO_BRIDGE, "v2": AUDIO_BRIDGE_V2}[VERSION]
ID_PREFIX = {"v1": "spec/audio-bridge/v1", "v2": "docs/specs/audio-bridge/v2"}[VERSION]  # v1 was frozen before the directories moved

problems: list[str] = []


def fail(msg):
    problems.append(msg)


def load(p):
    return json.loads((ROOT / p).read_text())


schemas = {}
for p in sorted((ROOT / "schemas").glob("*.schema.json")):
    s = json.loads(p.read_text())
    Draft202012Validator.check_schema(s)
    want = f"https://github.com/projectious-work/aibox/blob/main/{ID_PREFIX}/schemas/{p.name}"
    if s.get("$id") != want:
        fail(f"{p.name}: $id {s.get('$id')}")
    schemas[p.name.removesuffix(".schema.json")] = Draft202012Validator(s, format_checker=FormatChecker())

index = load("fixtures/INDEX.json")
on_disk = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
listed = sorted("fixtures/" + f for f in index["files"])
if on_disk != listed:
    fail(f"INDEX.json differs from disk: {sorted(set(on_disk) ^ set(listed))[:5]}")

for group in index["validate"]:
    v = schemas[group["schema"]]
    for f in group["valid"]:
        doc = load("fixtures/" + f)
        doc = doc[group["member"]] if "member" in group else doc
        errs = [e.message for e in v.iter_errors(doc)]
        if errs:
            fail(f"{f}: not valid under {group['schema']}: {errs[:2]}")
    for f in group["invalid"]:
        if not list(v.iter_errors(load("fixtures/" + f))):
            fail(f"{f}: accepted by {group['schema']} but listed invalid")

# declaration goldens
for p in sorted((ROOT / "fixtures/declarations").glob("*.devcontainer.json")):
    name = p.name.removesuffix(".devcontainer.json")
    doc = json.loads(ref.strip_jsonc(p.read_text()))
    if load(f"fixtures/declarations/{name}.expected.json") != {"entry": ref.inspect(doc)}:
        fail(f"declaration {name}: golden differs from the reference model")

# scenario goldens
for p in sorted((ROOT / "fixtures/diagnostics/scenarios").glob("*.json")):
    s = json.loads(p.read_text())
    fn = ref.container_check if s["scope"] == "container" else ref.host_check
    if load("fixtures/" + s["expected"]) != fn(s):
        fail(f"scenario {s['id']}: golden differs from the reference model")
    if s["expectedCalls"] != ref.CALLS:
        fail(f"scenario {s['id']}: expectedCalls differ from the reference model: {ref.CALLS}")
    if not list((ROOT / "fixtures" / s["expected"]).parent.glob(Path(s["expected"]).name)):
        fail(f"scenario {s['id']}: missing expected file")

# host plan invariants
forbidden = ("auth-anonymous", "0.0.0.0/0")
for p in sorted((ROOT / "fixtures/host-plan").glob("*.json")):
    plan = json.loads(p.read_text())
    ids = {s["id"] for s in plan["steps"]}
    undone = {s["undoes"] for s in plan["steps"] if s["kind"] == "undo"}
    for s in plan["steps"]:
        if s["changesHost"] and s["kind"] != "undo" and s["id"] not in undone:
            fail(f"{p.name}: step {s['id']} changes the host and has no undo")
        if s["undoes"] and s["undoes"] not in ids:
            fail(f"{p.name}: undo of unknown step")
        if s["kind"] == "verify" and s["changesHost"]:
            fail(f"{p.name}: verify step changes the host")
    text = json.dumps(plan)
    for bad in forbidden:
        if bad in text:
            fail(f"{p.name}: contains {bad}")
    acls = []
    for s in plan["steps"]:
        for line in (s.get("file") or {}).get("lines", []):
            for m in re.finditer(r"auth-ip-acl=([^\s\"]+)", line):
                acls.append(m.group(1))
                if s["kind"] != "undo" and not all(a in ("127.0.0.1", "<ENGINE_SUBNET>") for a in m.group(1).split(";")):
                    fail(f"{p.name}: ACL outside loopback and engine subnet: {m.group(1)}")
    configure = [s for s in plan["steps"] if s["kind"] == "configure"]
    if plan["route"] == "tcp":
        n = sum(1 for s in configure for l in (s.get("file") or {}).get("lines", []) if "auth-ip-acl=" in l)
        if n != 1 or plan["exposure"]["authentication"] != "ip_acl":
            fail(f"{p.name}: a TCP plan needs exactly one ACL line and authentication ip_acl")
    if plan["port"] not in (None, 4714) and not any(s["kind"] == "note" for s in plan["steps"]):
        fail(f"{p.name}: a plan for another port needs the update-definition note step")
    discover = " ".join(" ".join(s["argv"] or []) for s in plan["steps"] if s["kind"] == "discover")
    for s in configure:
        body = json.dumps(s)
        for ph, word in (("<ENGINE_SUBNET>", "Subnet"), ("<ENGINE_GATEWAY>", "Gateway")):
            if ph in body and word not in discover:
                fail(f"{p.name}: {ph} used without a discover step that prints it")
        if "listen=<ENGINE_GATEWAY>" in body and ".nofail" not in body and "nofail" not in body:
            fail(f"{p.name}: gateway listener without nofail guard")

# recipe fixtures vs interfaces
iface = load("interfaces.json")
for rid, meta in iface["recipes"].items():
    rec = load(meta["fixture"].removeprefix("") if meta["fixture"].startswith("fixtures/") else meta["fixture"])
    if rec["id"] != rid or rec["route"] != meta["route"] or rec["cells"] != meta["cells"]:
        fail(f"recipe {rid}: interfaces.json differs from the fixture")
if (ROOT / "fixtures/recipes/asound.conf").read_text() != (ROOT / iface["bridge"]["asoundConf"]).read_text():
    fail("asound.conf mismatch")
for cell, c in iface["targets"]["cells"].items():
    for plan in c.get("plans", [c["plan"]]):
        if not (ROOT / plan).is_file():
            fail(f"{cell}: missing plan {plan}")
    if c["recipe"] not in iface["recipes"]:
        fail(f"{cell}: unknown recipe")
for cause, _ in iface["diagnostics"]["causes"]:
    if cause not in schemas["audio-diagnostics"].schema["properties"]["diagnosis"]["properties"]["cause"]["enum"]:
        fail(f"cause {cause} not in the schema")
if sorted(iface["diagnostics"]["classes"]) != sorted(schemas["audio-diagnostics"].schema["properties"]["diagnosis"]["properties"]["class"]["enum"]):
    fail("diagnosis classes differ between interfaces.json and the schema")
if sorted(iface["inspection"]["findings"]) != sorted(schemas["audio-inspection"].schema["properties"]["findings"]["items"]["enum"]):
    fail("findings differ between interfaces.json and the schema")

# traceability
req = (ROOT / "requirements.md").read_text()
jny = (ROOT / "journeys.md").read_text()
rows = re.findall(r"^\| (AU-\d{3}) \|.*\| ([^|]+) \|$", req, re.M)
req_ids = [r[0] for r in rows]
if len(set(req_ids)) != len(req_ids):
    fail("duplicate requirement id")
journeys = re.findall(r"^### (J-AU-\d{2}):", jny, re.M)
cited = set()
for rid, js in rows:
    found = re.findall(r"J-AU-\d{2}", js)
    if not found:
        fail(f"{rid}: cites no journey")
    for j in found:
        cited.add(j)
        if j not in journeys:
            fail(f"{rid}: cites unknown journey {j}")
for j in journeys:
    if j not in cited:
        fail(f"{j}: cited by no requirement")
for block in re.split(r"^### ", jny, flags=re.M)[1:]:
    jid = block[:7]
    covers = set(re.findall(r"AU-\d{3}", re.search(r"\*\*Covers:\*\* (.*)", block).group(1)))
    expect = {rid for rid, js in rows if jid in js}
    if covers != expect:
        fail(f"{jid}: Covers differs from the requirement table: {sorted(covers ^ expect)[:4]}")
for item in iface["v0Disposition"]:
    for rid in item["reqs"]:
        if rid not in req_ids:
            fail(f"v0Disposition {item['item']}: unknown {rid}")
    if item["disposition"] not in ("preserved", "changed", "dropped"):
        fail(f"v0Disposition {item['item']}: disposition")

if problems:
    print("\n".join(problems))
    sys.exit(1)
print(f"audio-bridge@{VERSION}: {len(req_ids)} requirements, {len(journeys)} journeys, {len(on_disk)} fixtures ok")
