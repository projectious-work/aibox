#!/usr/bin/env python3
"""Check the recipes, the example and the opt-in rules of audio-bridge@v1 (AU-001, AU-010 to AU-017, AU-091).

Usage: check-audio-example.py

* the recipe fixtures hold exactly the recipes of interfaces.json, with the members AU-011 to AU-015 state;
* examples/audio selects exactly example.features, its audio members equal the recipe tcp-host-docker, its
  asound.conf is byte-equal to the fixture and it has no lifecycle command and no call of aibox-audio;
* no other example, template or starter file holds a member of bridge.signals;
* no recipe, example or host plan holds a member of bridge.forbidden.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_bridge_reference import strip_jsonc  # noqa: E402

SPEC = REPO / "docs/specs/audio-bridge/v1"
spec = json.loads((SPEC / "interfaces.json").read_text())
problems = []


def fail(message):
    problems.append(message)


recipes = {p.stem: json.loads(p.read_text()) for p in (SPEC / "fixtures/recipes").glob("*.json")}
if sorted(recipes) != sorted(spec["recipes"]):
    fail(f"recipes {sorted(recipes)} differ from interfaces.json {sorted(spec['recipes'])}")

forbidden = ["privileged", "capAdd", "securityOpt", "--network=host", "--ipc=host", "--pid=host", "--device=/dev/snd",
             "/dev/snd", "PULSE_COOKIE", "auth-anonymous", "0.0.0.0/0", "docker.sock"]
for rid, recipe in recipes.items():
    members = recipe["devcontainer"]
    env = members["containerEnv"]
    if env.get("PULSE_SERVER") is None or env.get("AUDIODRIVER") != "pulseaudio":
        fail(f"{rid}: PULSE_SERVER or AUDIODRIVER is not set as AU-011 states")
    if rid in ("tcp-host-docker", "tcp-linux-engine") and env["PULSE_SERVER"] != spec["bridge"]["defaultServer"]:
        fail(f"{rid}: the server is not the v0 default")
    run_args = members.get("runArgs") or []
    if (rid == "tcp-linux-engine") != bool(run_args) or (run_args and run_args != ["--add-host=host.docker.internal:host-gateway"]):
        fail(f"{rid}: runArgs {run_args} (AU-013)")
    if recipe["route"] == "tcp":
        port = re.search(r":(\d+)$", env["PULSE_SERVER"]).group(1)
        if members.get("portsAttributes", {}).get(port, {}).get("onAutoForward") != "ignore":
            fail(f"{rid}: the port {port} is not ignored on auto-forward (AU-012)")
    elif "portsAttributes" in members:
        fail(f"{rid}: the socket recipe sets portsAttributes")
    if not any(m.endswith("target=/etc/asound.conf,type=bind,readonly") for m in members["mounts"]):
        fail(f"{rid}: no read-only asound.conf mount (AU-015)")
    if rid == "socket-linux" and "source=${localEnv:XDG_RUNTIME_DIR}/pulse,target=/run/user/1000/pulse,type=bind,readonly" not in members["mounts"]:
        fail("socket-linux: the socket directory is not mounted read-only (AU-014)")
    text = json.dumps(recipe)
    for bad in forbidden:
        if bad in text:
            fail(f"{rid}: holds {bad}")
    if recipe["files"] != [{"path": ".devcontainer/audio/asound.conf", "fixture": "recipes/asound.conf"}]:
        fail(f"{rid}: files")

# AU-017: the example.
example_dir = REPO / spec["example"]["dir"]
definition = json.loads(strip_jsonc((example_dir / ".devcontainer/devcontainer.json").read_text()))
recipe = recipes[spec["example"]["recipe"]]["devcontainer"]
for member in ("containerEnv", "portsAttributes"):
    if definition.get(member) != recipe[member]:
        fail(f"example: {member} differs from the recipe")
if (definition.get("runArgs") or []) != recipe["runArgs"]:
    fail("example: runArgs differ from the recipe")
if not set(recipe["mounts"]) <= set(definition.get("mounts", [])):
    fail("example: the recipe mounts are not all present")
if sorted(definition.get("features", {})) != sorted(spec["example"]["features"]):
    fail(f"example: features {sorted(definition.get('features', {}))}")
for key in spec["feature"]["mustNotDeclare"]:
    if key.endswith("Command") and key in definition:
        fail(f"example: declares {key}")
if (example_dir / ".devcontainer/audio/asound.conf").read_bytes() != (SPEC / "fixtures/recipes/asound.conf").read_bytes():
    fail("example: asound.conf differs from the fixture")
for name in spec["example"]["files"]:
    if not (example_dir / name).is_file():
        fail(f"example: missing {name}")
text = (example_dir / ".devcontainer/devcontainer.json").read_text()
code = "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))
for bad in forbidden:
    if bad in code:
        fail(f"example: holds {bad}")
if "aibox-audio" in code:
    fail("example: a definition member calls aibox-audio")

# AU-001: no signal outside examples/audio.
signals = [r"aibox-features/audio/", r"PULSE_SERVER", r"/etc/asound\.conf", r"target=[^,\"]*/pulse(/native)?[,\"]"]
files = []
for root in ("examples", "templates"):
    for path in (REPO / root).rglob("*"):
        if path.is_file() and example_dir not in path.parents and "node_modules" not in path.parts:
            files.append(path)
for path in files:
    try:
        text = path.read_text()
    except UnicodeDecodeError:
        continue
    for pattern in signals:
        if re.search(pattern, text):
            fail(f"{path.relative_to(REPO)} holds a bridge signal ({pattern})")

# Plans hold no forbidden member.
for path in (SPEC / "fixtures/host-plan").glob("T0*.json"):
    text = path.read_text()
    for bad in ["auth-anonymous", "0.0.0.0/0", "PULSE_COOKIE", "::/0"]:
        if bad in text:
            fail(f"{path.name}: holds {bad}")

if problems:
    print("\n".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"audio example: {len(recipes)} recipes, {len(files)} other files checked")
