#!/usr/bin/env python3
"""A test double of aibox-audio for this suite's own unit tests. It computes documents with the reference model of the
specification and starts the recorded children the way the contract states. It is not the product."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO / "scripts/spec"))
import audio_bridge_reference as ref  # noqa: E402

SPEC = REPO / "docs/specs/audio-bridge/v1"
MODE = "release" if os.path.basename(sys.argv[0]) == "aibox-audio" else "test"
BREAK = os.environ.get("FAKE_AUDIO_BREAK", "")


def usage(msg):
    print(f"aibox-audio: usage: {msg}", file=sys.stderr)
    sys.exit(2)


def main(argv):
    a = list(argv)
    seam = {}
    out = []
    i = 0
    while i < len(a):
        if a[i].startswith("--test-"):
            if MODE != "test":
                usage("unknown option " + a[i])
            seam[a[i]] = a[i + 1]
            i += 2
            continue
        out.append(a[i])
        i += 1
    a = out
    if a == ["--version"]:
        print("aibox-audio 1.0.0")
        return 0
    if not a:
        usage("no command")
    fmt, flags = None, {}
    pos = []
    i = 0
    while i < len(a):
        t = a[i]
        if t in ("--format", "--seconds", "--port", "--route", "--target", "--server"):
            if i + 1 >= len(a):
                usage("missing value")
            flags[t] = a[i + 1]
            i += 2
        elif t in ("--play", "--input-test"):
            flags[t] = True
            i += 1
        elif t.startswith("-"):
            usage("unknown option " + t)
        else:
            pos.append(t)
            i += 1
    fmt = flags.get("--format", "human" if pos[:1] == ["check"] else "human")
    if fmt not in ("json", "human"):
        usage("bad format")
    if "--port" in flags and not (1024 <= int(flags["--port"]) <= 65535):
        usage("bad port")
    if "--seconds" in flags and not (1 <= int(flags["--seconds"]) <= 5):
        usage("bad seconds")
    if "--route" in flags and flags["--route"] not in ("tcp", "socket"):
        usage("bad route")
    if pos == ["host", "plan"]:
        return plan(flags, fmt)
    if pos not in (["check"], ["host", "check"]):
        usage("unknown command")
    return check(pos, flags, fmt, seam)


def plan(flags, fmt):
    t = flags.get("--target")
    if not t or t not in ("T01", "T02", "T03", "T04", "T05", "T06"):
        usage("unknown target")
    server, route = flags.get("--server", "pulseaudio"), flags.get("--route", "tcp")
    port = int(flags.get("--port", 4714))
    if route == "socket" and "--port" in flags:
        usage("port with socket")
    name = f"{t}-{server}-{route}" + ("-4800" if port == 4800 else "")
    f = SPEC / "fixtures/host-plan" / f"{name}.json"
    if port not in (4714, 4800) or not f.exists():
        f = SPEC / "fixtures/host-plan" / f"{t}-{server}-{route}.json"
        if not f.exists() or port not in (4714,):
            usage("no plan")
    print(f.read_text() if fmt == "json" else f"plan {name}")
    return 0


def check(pos, flags, fmt, seam):
    if MODE == "test":
        rundir = Path(os.environ["PATH"].split(":")[0]).parent / "rig"
        s = json.loads((rundir / "scenario.json").read_text())
    else:
        s = json.loads((SPEC / "fixtures/diagnostics/scenarios/c01-ready.json").read_text())
        s["probes"] = {}
        s["files"] = {}
    root = Path(seam.get("--test-root", "/"))
    s["flags"] = {}
    if flags.get("--play"):
        s["flags"]["play"] = True
    if flags.get("--input-test"):
        s["flags"]["inputTest"] = True
    for k, name, conv in (("--seconds", "seconds", int), ("--route", "route", str), ("--port", "port", int)):
        if k in flags:
            s["flags"][name] = conv(flags[k])
    if MODE != "test":
        import glob
        s["files"] = {"alsaPlugin": bool(glob.glob("/usr/lib/*/alsa-lib/libasound_module_pcm_pulse.so"))}
    fn = ref.container_check if s["scope"] == "container" else ref.host_check
    doc = fn(s)
    calls = list(ref.CALLS)
    if MODE == "test":
        if (root / ".dockerenv").exists() or (root / "run/.containerenv").exists():
            if pos == ["host", "check"]:
                s2 = dict(s)
                s2["inContainer"] = True
                doc = ref.host_check(s2)
                calls = []
        if os.environ.get("FAKE_AUDIO_BREAK") == "leak":
            print(s["probes"].get("pactl info", {}).get("stdout", "") or "", file=sys.stderr)
        n = int(flags.get("--seconds", 2))
        for key in calls:
            argv, _, server = key.partition("@")
            argv = argv.split(" ")
            if key == "parec":
                argv = ["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--device=@DEFAULT_SOURCE@"]
            if argv[0] == "pactl" and not server and s["scope"] == "host":
                server = f"unix:{os.environ.get('XDG_RUNTIME_DIR', '')}/pulse/native" if s["platform"] == "linux" else f"tcp:127.0.0.1:{flags.get('--port', 4714)}"
            run_child(argv, server or None, n, key)
    if fmt == "json":
        print(json.dumps(doc, indent=2))
    else:
        print(f"verdict {doc['verdict']} diagnosis {doc['diagnosis']['class']}")
        for c in doc["checks"]:
            print(f"{c['id']} {c['status']}")
    return {"ready": 0, "ready_with_warnings": 0, "not_ready": 1, "incomplete": 3}[doc["verdict"]]


def run_child(argv, server, n, key):
    tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
    os.chmod(tmp, 0o700)
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "HOME": tmp, "XDG_CONFIG_HOME": tmp}
    for k in ("XDG_RUNTIME_DIR", "AUDIODRIVER", "PULSE_SERVER"):
        if k in os.environ:
            env[k] = os.environ[k]
    if server:
        env["PULSE_SERVER"] = server
    if BREAK == "lang":
        env["LANG"] = "C"
    try:
        if argv[0] == "parec":
            print(f"aibox-audio: reading the microphone for {n} seconds; no audio is kept.", file=sys.stderr, flush=True)
            p = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            time.sleep(n)
            p.send_signal(signal.SIGTERM)
            try:
                p.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
            return
        limit = 5 if argv[0] in ("pactl", "ss", "lsof", "launchctl", "pgrep") else 10
        try:
            subprocess.run(argv, env=env, capture_output=True, timeout=limit)
        except subprocess.TimeoutExpired:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
