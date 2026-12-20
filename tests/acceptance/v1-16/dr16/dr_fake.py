"""The fake `devcontainer` and runtime executables of the doctor journeys.

They answer exactly the argument vectors of doctor@v3 readOnly.probes.operator.children from facts.json in their state
directory and record every call (calls.log); any other vector is recorded in unexpected.log and answered with exit 125, so
a doctor that starts anything else fails the journey. The facts follow `testSeams.realize` (operator.*) of the contract.
"""
from __future__ import annotations

import json
import os
import sys
import time


def _log(sdir, name, entry):
    with open(os.path.join(sdir, name), "a") as fh:
        fh.write(json.dumps(entry) + "\n")


def main(role: str, sdir: str, launcher: str) -> None:
    f = json.load(open(os.path.join(sdir, "facts.json")))
    args = sys.argv[1:]
    _log(sdir, "calls.log", {"role": role, "argv": [launcher] + args, "cwd": os.getcwd(), "t": time.time(), "pid": os.getpid(),
                             "env": dict(os.environ)})
    delay = f.get("delaySeconds", 0)
    out, code = None, 0
    if role == "devcontainer":
        if args == ["--version"]:
            if f["devcontainerCli"] == "crashed":
                sys.stderr.write("devcontainer: crashed\n")
                sys.exit(1)
            if f.get("endlessOutput"):
                chunk = b"x" * 65536
                try:
                    while True:
                        os.write(1, chunk)
                except OSError:
                    os._exit(0)
            out = {"pinned": "0.89.0", "other": "0.88.0"}.get(f["devcontainerCli"], "0.89.0") + "\n"
    else:
        a = args
        if a == ["info", "--format", "{{.ID}}"]:
            if f["engine"] == "down":
                sys.stderr.write("Cannot connect to the Docker daemon\n")
                sys.exit(1)
            out = f["engineId"] + "\n"
        elif a == ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]:
            if f.get("endpointUnreadable"):
                sys.stderr.write("context inspect: cannot read the context\n")
                sys.exit(1)
            out = f["endpoint"] + "\n"
        elif a[:3] == ["ps", "-a", "--no-trunc"] and a[-2:] == ["--format", "{{.ID}}"]:
            if f.get("environmentsUnreadable"):
                sys.stderr.write("ps: cannot list the containers\n")
                sys.exit(1)
            out = "".join(c["id"] + "\n" for c in f["containers"])
        elif a[:3] == ["inspect", "--type", "container"] and len(a) == 4:
            c = next((c for c in f["containers"] if c["id"] == a[3]), None)
            if c is None:
                sys.stderr.write("Error: No such container\n")
                sys.exit(1)
            out = json.dumps([{"Id": c["id"], "Created": "2026-01-01T00:00:00Z", "Name": "/ws",
                               "State": {"Status": "running", "Running": True},
                               "Config": {"Labels": c["labels"], "Image": f["imageRef"]}, "Image": f["imageId"],
                               "Mounts": [], "NetworkSettings": {"Networks": {"bridge": {}}}}])
        elif a[:2] == ["image", "inspect"] and len(a) == 3:
            out = json.dumps([{"Id": f["imageId"], "RepoTags": [f["imageRef"]], "Architecture": "amd64", "Os": "linux"}])
        else:
            _log(sdir, "unexpected.log", [launcher] + a)
            sys.stderr.write("unexpected argv\n")
            sys.exit(125)
    if out is None:
        _log(sdir, "unexpected.log", [launcher] + args)
        sys.stderr.write("unexpected argv\n")
        sys.exit(125)
    if delay:
        time.sleep(delay)
    sys.stdout.write(out)
    sys.stdout.flush()
    os._exit(code)
