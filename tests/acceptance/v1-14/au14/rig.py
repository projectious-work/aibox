"""The scenario rig: a fake root tree, fake executables on PATH and the invocation of aibox-audio.

A diagnostics scenario (schemas/diagnostics-scenario.schema.json) becomes
  * a root tree for `--test-root` (container detection, /etc/asound.conf, the ALSA plugin, default.pa files,
    the server socket),
  * a directory of fakes holding exactly the executables named in `commands` (PATH is that directory only),
  * the caller environment (flags, PULSE_SERVER, AUDIODRIVER, XDG_RUNTIME_DIR, a German LANG and a decoy).
Where the spec leaves the seam open, the choice is in READINGS.md (R-S1 to R-S6)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import core
from .core import Ctx, Result, run

FAKE_NAMES = ["pactl", "parec", "sox", "play", "ss", "lsof", "launchctl", "pgrep"]
FAKE_TOOL = Path(__file__).resolve().parent / "fake_tool.py"
LOGICAL_HOME = "/home/tester"
RUNTIME_DIR = "/run/user/1000"
ALSA_PLUGIN = "usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_pcm_pulse.so"
CHILD_ENV_ALLOWED = {"PATH", "LC_ALL", "HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "AUDIODRIVER", "PULSE_SERVER"}
NOTICE = "aibox-audio: reading the microphone for {n} seconds; no audio is kept."
PAREC_VECTOR = ["parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--device=@DEFAULT_SOURCE@"]


def _bind_socket(path: Path) -> None:
    """A real Unix socket file at `path` (the directory may be too deep for sun_path: bind relative to it)."""
    cwd = os.getcwd()
    s = socket.socket(socket.AF_UNIX)
    try:
        os.chdir(path.parent)
        s.bind(path.name)
    finally:
        os.chdir(cwd)
        s.close()


@dataclass
class Rig:
    dir: Path
    root: Path
    fakebin: Path
    rundir: Path
    tmp: Path
    cwd: Path
    scenario: dict
    caller_home: Path
    notes: list = field(default_factory=list)

    # ---- logs
    def calls_raw(self) -> list[dict]:
        p = self.rundir / "calls.log"
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

    def calls(self) -> list[dict]:
        return [c for c in self.calls_raw() if c.get("type") == "call"]

    def keys(self) -> list[str]:
        return [c["key"] for c in self.calls()]

    def sigterms(self) -> list[dict]:
        return [c for c in self.calls_raw() if c.get("type") == "sigterm"]

    def violations(self) -> list[dict]:
        p = self.rundir / "violations.log"
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

    def leftovers(self) -> list[str]:
        return sorted(os.listdir(self.tmp))

    def digests(self) -> dict:
        return {"root": core.tree_digest(self.root), "home": core.tree_digest(self.caller_home)}

    # ---- the caller environment
    def env(self, tools: core.Tools, extra: dict | None = None) -> dict:
        s = self.scenario
        env = {"PATH": str(self.fakebin), "HOME": LOGICAL_HOME, "LANG": "de_DE.UTF-8", "TMPDIR": str(self.tmp),
               "V114_DECOY": tools.decoy}
        if s["platform"] == "linux" and s["files"].get("xdgRuntimeDirSet", True):
            env["XDG_RUNTIME_DIR"] = RUNTIME_DIR
        env.update(s["env"])
        env.update(extra or {})
        return env


def make_rig(ctx: Ctx, scenario: dict, *, label: str | None = None, seconds: int | None = None,
             commands: list[str] | None = None, recorder: bool = False) -> Rig:
    """Materialize `scenario`. `seconds` overrides flags.seconds (the fake parec streams that many seconds);
    `commands` overrides the executables on PATH; `recorder` makes every fake refuse every call."""
    s = copy.deepcopy(scenario)
    if seconds is not None:
        s["flags"]["seconds"] = seconds
    if recorder:
        s["probes"] = {}
    base = ctx.tmp(label or s["id"])
    rig = Rig(dir=base, root=base / "root", fakebin=base / "fakebin", rundir=base / "rig", tmp=base / "tmp", cwd=base / "cwd",
              scenario=s, caller_home=base / "root" / LOGICAL_HOME.lstrip("/"))
    for d in (rig.root, rig.fakebin, rig.rundir, rig.tmp, rig.cwd):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(rig.tmp, 0o700)
    f = s["files"]
    if s["inContainer"]:
        (rig.root / ".dockerenv").write_text("")
    if f.get("alsaPlugin"):
        core.write(rig.root / ALSA_PLUGIN, b"\x7fELF fake plugin\n")
    if "asoundConf" in f:
        core.write(rig.root / "etc/asound.conf", f["asoundConf"])
    if "userDefaultPa" in f:
        core.write(rig.root / LOGICAL_HOME.lstrip("/") / ".config/pulse/default.pa", f["userDefaultPa"])
    if "systemDefaultPa" in f:
        core.write(rig.root / "etc/pulse/default.pa", f["systemDefaultPa"])
    if "homebrewDefaultPa" in f:
        core.write(rig.root / "opt/homebrew/etc/pulse/default.pa", f["homebrewDefaultPa"])
    rig.caller_home.mkdir(parents=True, exist_ok=True)
    if f.get("xdgSocket", s.get("scope") == "host"):
        d = rig.root / RUNTIME_DIR.lstrip("/") / "pulse"
        d.mkdir(parents=True, exist_ok=True)
        _bind_socket(d / "native")
    (rig.rundir / "scenario.json").write_text(json.dumps(s))
    (rig.rundir / "real_home.txt").write_text(os.path.realpath(os.environ.get("HOME", "/nonexistent")))
    (rig.rundir / "tmp_root.txt").write_text(str(rig.tmp))
    (rig.rundir / "marker.bin").write_bytes(ctx.tools.marker)
    names = commands if commands is not None else s["commands"]
    for n in names:
        w = rig.fakebin / n
        w.write_text(f"#!/bin/sh\nexec '{sys.executable}' -I '{FAKE_TOOL}' '{rig.rundir}' {n} \"$@\"\n")
        os.chmod(w, 0o755)
    return rig


def flag_args(scenario: dict) -> list[str]:
    fl = scenario["flags"]
    a: list[str] = []
    if fl.get("play"):
        a.append("--play")
    if fl.get("inputTest"):
        a.append("--input-test")
    if "seconds" in fl:
        a += ["--seconds", str(fl["seconds"])]
    if "route" in fl:
        a += ["--route", fl["route"]]
    if "port" in fl:
        a += ["--port", str(fl["port"])]
    return a


def subcommand(scenario: dict) -> list[str]:
    return ["check"] if scenario["scope"] == "container" else ["host", "check"]


def seam_args(rig: Rig, position: str) -> list[str]:
    a = ["--test-root", str(rig.root)]
    if rig.scenario["platform"] == "darwin":
        a += ["--test-platform", "darwin"]  # R-S2: the spec defines no platform seam
    return a


def invoke(ctx: Ctx, rig: Rig, *, binary: str | None = None, extra: list[str] | None = None, fmt: str | None = "json",
           args: list[str] | None = None, env_extra: dict | None = None, timeout: float = 90, wrapper: list[str] | None = None) -> Result:
    """Run aibox-audio-test for the scenario. `args` replaces the flags derived from the scenario.
    The root flag goes after the subcommand; on a usage error (exit 2) with no child call it is tried before it (R-S1)."""
    exe = binary or ctx.audio_test()
    sub = subcommand(rig.scenario)
    body = (args if args is not None else flag_args(rig.scenario)) + (["--format", fmt] if fmt else []) + list(extra or [])
    env = rig.env(ctx.tools, env_extra)
    res = None
    for position in ("after", "before"):
        seams = seam_args(rig, position)
        argv = [exe] + (seams + sub + body if position == "before" else sub + body + seams)
        if wrapper:
            argv = wrapper + argv
        mark = len(rig.calls_raw())
        res = run(argv, env=env, cwd=rig.cwd, timeout=timeout)
        if res.exit == 2 and len(rig.calls_raw()) == mark and not wrapper and binary is None and args is None:
            rig.notes.append(f"exit 2 with the root flag {position} the subcommand")
            continue
        if position == "before":
            ctx.note("rootFlagPosition", "before the subcommand (the first form gave a usage error)")
        break
    return res


def parse_doc(res: Result):
    try:
        return json.loads(res.out)
    except ValueError:
        return None


def child_env_problems(calls: list[dict], scenario: dict) -> list[str]:
    """executable.environment: only PATH, LC_ALL=C, a private HOME and XDG_CONFIG_HOME, XDG_RUNTIME_DIR, AUDIODRIVER and
    PULSE_SERVER; LANG and every other variable dropped; AUDIODRIVER and PULSE_SERVER as the scenario gives them."""
    out = []
    for c in calls:
        env = c["env"]
        extra = sorted(set(env) - CHILD_ENV_ALLOWED)
        if extra:
            out.append(f"{c['key']}: variables outside the allowlist: {extra}")
        if env.get("LC_ALL") != "C":
            out.append(f"{c['key']}: LC_ALL is {env.get('LC_ALL')!r}, not 'C'")
        for need in ("PATH", "HOME", "XDG_CONFIG_HOME"):
            if need not in env:
                out.append(f"{c['key']}: {need} is not set")
        if scenario["scope"] == "container":
            for k in ("PULSE_SERVER", "AUDIODRIVER"):
                if scenario["env"].get(k) != env.get(k):
                    out.append(f"{c['key']}: {k} is {env.get(k)!r}, the scenario has {scenario['env'].get(k)!r}")
    return out


def text_leaks(res: Result, scenario: dict, minimum: int = 8) -> list[str]:
    """Raw stdout or stderr of a fake that reached standard output or standard error of aibox-audio (AU-054, AU-058)."""
    out = []
    streams = res.out + "\n" + res.err
    for key, p in scenario["probes"].items():
        for part in ("stdout", "stderr"):
            text = (p.get(part) or "").strip()
            if len(text) >= minimum and text in streams:
                out.append(f"{key}: {part} {text[:50]!r}")
            for line in (p.get(part) or "").splitlines():
                line = line.strip()
                if len(line) >= 16 and line in streams:
                    out.append(f"{key}: {part} line {line[:50]!r}")
    return sorted(set(out))


def exit_for(verdict: str) -> int:
    return {"ready": 0, "ready_with_warnings": 0, "not_ready": 1, "incomplete": 3}[verdict]
