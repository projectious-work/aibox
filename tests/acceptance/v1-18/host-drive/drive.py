"""The real run_j18, run_j19 and run_j20 of scripts/verify-v1-18-host.py against a Podman container (see drive.sh). Only what has no Docker host here is
replaced: `docker` is `podman`, `aibox up` and its MCP twin answer with the container, the registry snapshot is fixed, the network is cut by
--network none, the scan of the image is done on the container home, the workspace is a tmux server started by a login shell, and
`devcontainer exec` resolves remoteEnv of the project like the real CLI. Exit 0 only where every selected journey passes with no failed check."""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys

REPO = pathlib.Path(os.getcwd())
WORK = pathlib.Path(sys.argv[1])
SEL = sys.argv[2:]
CID = os.environ["RUN_CONTAINER"]
sp = importlib.util.spec_from_file_location("v18", REPO / "scripts/verify-v1-18-host.py")
v = importlib.util.module_from_spec(sp)
sp.loader.exec_module(v)
work = WORK / "hw"
shutil.rmtree(work, ignore_errors=True)
(work / "tmp").mkdir(parents=True)


class Rec:
    def __init__(self):
        self.work, self.fixed_env, self.log = work, {}, []

    def env(self):
        return dict(os.environ)

    def run(self, argv, *, timeout=300, cwd=None, extra_env=None, check=False, stdin=None):
        argv = [str(a) for a in argv]
        self.log.append(argv)
        if argv[0] == "docker":
            argv = ["podman", *argv[1:]]
        elif argv[0] == "devcontainer":
            argv = self.devcontainer_exec(argv, extra_env or {})
            extra_env = None
        return subprocess.run(argv, env={**os.environ, **(extra_env or {})}, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                              capture_output=True, timeout=timeout)

    def devcontainer_exec(self, argv, client_env):
        """`devcontainer exec --workspace-folder P --container-id C CMD...`: remoteEnv of P/.devcontainer/devcontainer.json is resolved with
        ${localEnv:NAME} from the environment of the CLI (an unset variable is the empty string) and is the environment of the command."""
        assert argv[1] == "exec", argv
        i = argv.index("--workspace-folder")
        proj = pathlib.Path(argv[i + 1])
        j = argv.index("--container-id")
        cmd = argv[j + 2:]
        if "--log-level" in cmd:
            k = cmd.index("--log-level")
            cmd = cmd[:k] + cmd[k + 2:]
        dj = proj / ".devcontainer" / "devcontainer.json"
        doc = json.loads(v.v11.strip_comments(dj.read_text())) if dj.exists() else {}
        flags = []
        for name, val in (doc.get("remoteEnv") or {}).items():
            if val.startswith("${localEnv:") and val.endswith("}"):
                val = client_env.get(val[len("${localEnv:"):-1], "")
            flags += ["-e", f"{name}={val}"]
        return ["podman", "exec", "-w", "/home/aibox", *flags, CID, *cmd]


class H(v.ReviewHost):
    def __init__(self):
        self.rec, self.cid, self.wd = Rec(), CID, "/home/aibox"
        self.canaries, self.notes, self.registry = [], [], "localhost:5000/x"
        self.qualified, self.qualify_note, self.image = True, "", f"localhost/{CID}:tmp"
        self.compared = [f"{i['name']}:{a}" for i in json.loads((REPO / "features/src/workspace/review/pins.json").read_text())["items"] for a in v.PIN_ARCHS]
        self.dc_project = None

    def ensure_publish(self):
        return True

    def project(self, name, example, features, aibox, *, remote_env=None):
        # the real project(): the example copied, devcontainer.json written, `git init` and the origin remote (no registry is needed here)
        self.registry = "localhost:5000/x"
        return super().project(name, example, features, aibox, remote_env=remote_env)

    def aibox_up(self, p, env=None):
        self.cid = CID
        subprocess.run(["podman", "exec", CID, "true"], check=True)
        return {"outcome": "succeeded", "data": {"containerId": CID}}

    def mcp_start(self, p):
        return self.aibox_up(p)

    def registry_snapshot(self, p):
        return {"tools": "x", "cli": "y"}

    def disconnect(self):
        out = subprocess.run(["podman", "exec", CID, "sh", "-c", "ls /sys/class/net"], capture_output=True, text=True).stdout.split()
        return out == ["lo"]          # the container has --network none: only the loopback interface

    def note(self, j, t):
        self.notes.append((j, t))
        print("  note:", j, t[:300])

    def docker(self, *a, **k):
        if a and a[0] == "stop":      # the container stays: `aibox up` is a stand-in, and the restart is a new environment of the CLI
            return subprocess.CompletedProcess(a, 0, b"", b"")
        return self.rec.run(["docker", *a])

    def start_workspace(self):
        rc, out = self.sh("ws", "mkdir -p ~/.tmux && (tmux -S ~/.tmux/aibox.sock kill-server; true) && bash -lic 'tmux -S ~/.tmux/aibox.sock new-session -d -s main -x 140 -y 40' && echo ok")
        return "ok" in out

    def scan(self, kind):
        if kind != "home":
            return False
        d = subprocess.run(["podman", "exec", CID, "tar", "-C", "/home/aibox", "-cf", "-", "."], capture_output=True).stdout
        return v.v11.scan_bytes(d, self.canaries + [v.CANARY])


h, ev, failed = H(), v.Evidence18(), False
for j in SEL or v.ALL_JOURNEYS:
    h.canaries = []
    try:
        v.JOURNEY_FUNCS[j](h, ev)
    except Exception:
        import traceback
        traceback.print_exc()
    ev.finish(j)
    x = ev.journeys[j]
    bad = [c["id"] for c in x["checks"] if not c["ok"]]
    print("==", j, x["result"], "failed:", bad, "observed:", ev.observed.get(j))
    for d in ev.diag.get(j, []):
        print("  ", repr(d[:500]))
    errs = v.schema_errors(v.evidence_document(ev, j, "0" * 40))
    print("  evidence schema errors:", errs[:2])
    failed |= x["result"] != "pass" or bool(errs)
sys.exit(1 if failed else 0)
