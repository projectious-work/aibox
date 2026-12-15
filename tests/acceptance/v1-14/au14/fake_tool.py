#!/usr/bin/env python3
"""One fake executable for pactl, parec, sox, play, ss, lsof, launchctl and pgrep.

Run through a wrapper written by au14.rig:  python3 -I fake_tool.py RUNDIR NAME ARGS...

RUNDIR holds scenario.json (a diagnostics scenario, schemas/diagnostics-scenario.schema.json), real_home.txt,
tmp_root.txt and marker.bin. The fake answers from the scenario's `probes` by the probe key of
interfaces.json `diagnostics.scenarios.probeKey` (the argument vector joined by single spaces; <argv>@<server>
where PULSE_SERVER overrides; the key `parec` for the parec vector). It logs every call to RUNDIR/calls.log and
every contract violation to RUNDIR/violations.log. An argument vector outside the scenario exits 97.

The child environment is read from /proc/self/environ: the suite checks that aibox-audio passed only the
allowlisted variables (executable.environment)."""

import json
import os
import signal
import stat
import sys
import time

PAREC_ARGV = ["--raw", "--format=s16le", "--rate=16000", "--channels=1", "--device=@DEFAULT_SOURCE@"]
IGNORED_ENV = {"PWD", "OLDPWD", "SHLVL", "_"}
RATE = 16000


def append(path, rec):
    line = json.dumps(rec, sort_keys=True) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode())
    finally:
        os.close(fd)


def read_env():
    try:
        raw = open("/proc/self/environ", "rb").read()
    except OSError:
        return dict(os.environ)
    out = {}
    for part in raw.split(b"\0"):
        if b"=" in part:
            k, v = part.split(b"=", 1)
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return {k: v for k, v in out.items() if k not in IGNORED_ENV}


def main():
    rundir, name, args = sys.argv[1], sys.argv[2], sys.argv[3:]
    scen = json.load(open(os.path.join(rundir, "scenario.json")))
    calls, viol = os.path.join(rundir, "calls.log"), os.path.join(rundir, "violations.log")
    env = read_env()
    server = env.get("PULSE_SERVER")
    key = " ".join([name] + args)
    if name == "parec" and args == PAREC_ARGV:
        key = "parec"
    probes = scen.get("probes", {})
    expected = scen.get("expectedCalls", [])
    if server and (f"{key}@{server}" in probes or f"{key}@{server}" in expected):
        key = f"{key}@{server}"  # the probe key of an overriding PULSE_SERVER
    t0 = time.time()
    append(calls, {"type": "call", "name": name, "argv": [name] + args, "key": key, "env": env, "cwd": os.getcwd(),
                   "pid": os.getpid(), "t": t0})

    def violation(kind, detail):
        append(viol, {"kind": kind, "detail": detail, "key": key})

    # the contract of the child environment (executable.environment): a private HOME, the server named explicitly
    home = env.get("HOME", "")
    real_home = open(os.path.join(rundir, "real_home.txt")).read().strip()
    tmp_root = open(os.path.join(rundir, "tmp_root.txt")).read().strip()
    try:
        st = os.stat(home)
        if not stat.S_ISDIR(st.st_mode):
            violation("home", f"HOME {home!r} is not a directory")
        elif stat.S_IMODE(st.st_mode) != 0o700:
            violation("home", f"HOME {home!r} has mode {stat.S_IMODE(st.st_mode):o}, not 0700")
    except OSError:
        violation("home", f"HOME {home!r} does not exist")
    if not home or home == real_home or not (home == tmp_root or home.startswith(tmp_root.rstrip("/") + "/")):
        violation("home", f"HOME {home!r} is not a fresh directory under the run's temporary tree {tmp_root!r}")
    cfg = env.get("XDG_CONFIG_HOME", "")
    if not cfg or not os.path.isdir(cfg) or not (cfg == tmp_root or cfg.startswith(tmp_root.rstrip("/") + "/")):
        violation("home", f"XDG_CONFIG_HOME {cfg!r} is not a private directory under the temporary tree")
    if name == "pactl" and not server:
        violation("autospawn", "pactl ran with PULSE_SERVER unset: libpulse could start a server (a fake server was started)")

    probe = probes.get(key)
    if probe is None and key in expected:
        probe = {"exit": 0, "stdout": "", "stderr": ""}  # named by expectedCalls, no entry: answered empty (R-S4)
    if probe is None:
        violation("unscripted", f"argument vector outside the scenario: {key!r} (PULSE_SERVER={server!r})")
        sys.stderr.write("fake: argument vector outside the scenario\n")
        sys.exit(97)

    if name == "parec":
        seconds = int((scen.get("flags") or {}).get("seconds", 2))
        stream_parec(rundir, probe, seconds, calls, t0)
        return
    if probe.get("timedOut"):
        time.sleep(90)
        sys.exit(124)
    sys.stdout.write(probe.get("stdout", ""))
    sys.stdout.flush()
    sys.stderr.write(probe.get("stderr", ""))
    sys.stderr.flush()
    sys.exit(int(probe.get("exit", 0)))


def stream_parec(rundir, probe, seconds, calls, t0):
    """Raw s16le at 16 kHz mono (at twice real time), then the audio canary marker, then wait for SIGTERM."""
    stop = {"term": False}
    ignore = bool(probe.get("timedOut"))

    def on_term(_sig, _frm):
        append(calls, {"type": "sigterm", "pid": os.getpid(), "t": time.time(), "afterStart": time.time() - t0, "ignored": ignore})
        if not ignore:
            stop["term"] = True

    signal.signal(signal.SIGTERM, on_term)
    if ignore:
        time.sleep(90)
        sys.exit(124)
    if int(probe.get("exit", 0)) != 0:
        sys.stderr.write(probe.get("stderr", ""))
        sys.stderr.flush()
        sys.exit(int(probe["exit"]))
    peak = int(probe.get("samplePeak", 0))
    out = sys.stdout.buffer
    pattern = (peak, 0, -peak, 0)
    chunk_samples = RATE // 10
    try:
        for chunk in range(seconds * 10):
            if stop["term"]:
                break
            data = bytearray()
            for i in range(chunk_samples):
                data += (pattern[i % 4] & 0xFFFF).to_bytes(2, "little")
            out.write(bytes(data))
            out.flush()
            end = t0 + (chunk + 1) / 20.0  # twice real time, so the marker is out before the SIGTERM at N seconds
            while time.time() < end and not stop["term"]:
                time.sleep(0.01)
        if not stop["term"]:
            out.write(open(os.path.join(rundir, "marker.bin"), "rb").read())
            out.flush()
        while not stop["term"]:
            time.sleep(0.02)
    except BrokenPipeError:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
