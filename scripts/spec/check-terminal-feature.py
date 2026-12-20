#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Static checks of the Feature workspace/terminal (terminal-workspace@v1 TW-008, TW-022, J-TW-04).

Usage: check-terminal-feature.py [--require-verified]

* pins.json is valid against schemas/pins.schema.json, has one entry per third-party item of
  delivery.items, is canonical two-space JSON (the reader of install.sh depends on that form) and,
  with --require-verified, holds no entry whose status is not verified (the release gate; the
  offline gate lists the unverified entries and does not fail on them);
* the draft fixtures that must be refused are refused by the schema;
* install.sh reads the target first (af_init), verifies SHA256SUMS before the first change, names
  no path outside delivery.feature.installs, installs no TPM, resurrect or continuum, and the
  Feature metadata declares no lifecycle hook, mount or privilege;
* harness/aibox-attention.entries.json equals the fixture of the specification.
"""
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "docs/specs/terminal-workspace/v1"
FEATURE = REPO / "features/src/workspace/terminal"
require_verified = "--require-verified" in sys.argv[1:]
problems = []

interfaces = json.loads((SPEC / "interfaces.json").read_text())
schema = json.loads((SPEC / "schemas/pins.schema.json").read_text())
validator = Draft202012Validator(schema, format_checker=FormatChecker())
pins_text = (FEATURE / "pins.json").read_text()
pins = json.loads(pins_text)
for error in validator.iter_errors(pins):
    problems.append(f"pins.json: {error.message}")
if pins_text != json.dumps(pins, indent=2, ensure_ascii=False) + "\n":
    problems.append("pins.json is not canonical two-space JSON")
third_party = [i["name"] for i in interfaces["delivery"]["items"] if i["method"] != "built"]
if sorted(i["name"] for i in pins["items"]) != sorted(third_party):
    problems.append(f"pins.json items {sorted(i['name'] for i in pins['items'])} differ from delivery.items {sorted(third_party)}")
unverified = [i["name"] for i in pins["items"] if i["status"] != "verified"]
for item in pins["items"]:
    if item["status"] == "verified":
        values = [item.get("version") if item["kind"] != "git-archive" else item.get("commit"), *(item.get("sha256") or {}).values()]
        if item["kind"] == "debian-package":
            values = [item.get("version")]
        if any(v is None for v in values):
            problems.append(f"pins.json: verified entry {item['name']} holds a null value")
    elif item["status"] == "unverified" and not item.get("check"):
        problems.append(f"pins.json: unverified entry {item['name']} has no check step")
if require_verified and unverified:
    problems.append(f"pins.json holds unverified entries: {', '.join(unverified)}")
for invalid in sorted((SPEC / "fixtures/delivery/invalid").glob("*.json")):
    if not list(validator.iter_errors(json.loads(invalid.read_text()))):
        problems.append(f"{invalid.name} is accepted by the pins schema")

install = (FEATURE / "install.sh").read_text()
if not install.index("af_init") < install.index("sha256sum") < install.index("af_apt_install tmux"):
    problems.append("install.sh must call af_init, then verify SHA256SUMS, before the first change")
if install.index("af_init") > install.index("af_apt_install") or install.index("af_init") > install.index("install -d"):
    problems.append("install.sh changes the image before af_init")
allowed = [p.split(" ")[0].replace("<featureVersion>", "1.1.0") for p in interfaces["delivery"]["feature"]["installs"]]
for path in re.findall(r"(?<![\w$.])(/(?:usr|etc|opt|var|home)/[A-Za-z0-9_./<>-]*)", re.sub(r"(?m)^\s*#.*$", "", install)):
    path = path.rstrip("/.").replace("$version", "1.1.0")
    if not any(path == a or path.startswith(a.rstrip("/") + "/") or a.startswith(path) for a in allowed) and not path.startswith("/usr/local/share/aibox"):
        problems.append(f"install.sh names a path outside delivery.feature.installs: {path}")
if re.search(r"tpm|resurrect|continuum", install, flags=re.I) and "installs neither TPM" not in install:
    problems.append("install.sh mentions TPM, resurrect or continuum outside its statement of exclusion")
metadata = json.loads((FEATURE / "devcontainer-feature.json").read_text())
for key in ("mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "containerEnv", "onCreateCommand", "updateContentCommand",
            "postCreateCommand", "postStartCommand", "postAttachCommand", "initializeCommand", "customizations"):
    if key in metadata:
        problems.append(f"devcontainer-feature.json declares {key}")
if metadata.get("installsAfter") != ["ghcr.io/projectious-work/aibox-features/workspace/runtime"] or "dependsOn" in metadata:
    problems.append("devcontainer-feature.json must order the Feature after workspace/runtime without requiring it")
if (FEATURE / "harness/aibox-attention.entries.json").read_bytes() != (SPEC / "fixtures/managed/aibox-attention.entries.json").read_bytes():
    problems.append("harness/aibox-attention.entries.json differs from the fixture")
profile = (FEATURE / "profile.d/aibox-tmux.sh").read_text()
if "exec aibox-tmux session" not in profile or "AIBOX_TMUX_AUTOSTART" not in profile:
    problems.append("profile.d/aibox-tmux.sh lacks the entry or its opt-out")

for line in problems:
    print(line, file=sys.stderr)
print(f"terminal feature: {len(pins['items'])} pins ({len(unverified)} unverified: {', '.join(unverified) or 'none'}), failed {len(problems)}")
sys.exit(1 if problems else 0)
