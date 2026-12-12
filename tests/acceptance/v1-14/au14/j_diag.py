"""J-AU-06 to J-AU-09, J-AU-12 and J-AU-15: the helper executable against the diagnostics scenarios."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from . import core, rig as R
from .core import Ctx, MissingInput, canon, journey, json_diff, run, scan_bytes, scan_tree, schema_errors
from .rig import NOTICE, exit_for, make_rig, invoke, parse_doc

LIMITS = {"c08-timeout": 5, "c21-sources-timeout": 5, "c22-play-timeout": 10}


def check_run(ctx: Ctx, sid: str, scenario: dict, want: dict, rig: R.Rig, res: core.Result, *, before: dict,
              schema: dict, label: str | None = None) -> dict | None:
    """The checks every scenario run has in common (AU-052, AU-056, AU-057, AU-058, AU-063)."""
    L = label or sid
    doc = parse_doc(res)
    ctx.check(doc is not None and "\x1b" not in res.out and "\x1b" not in res.err,
              f"{L}: standard output is exactly one JSON document without a control sequence", res.describe())
    if doc is None:
        return None
    ctx.check(not schema_errors(doc, schema), f"{L}: the document validates against audio-diagnostics.schema.json",
              schema_errors(doc, schema))
    ctx.check(canon(doc) == canon(want), f"{L}: the document equals fixtures/{scenario['expected']}", json_diff(doc, want))
    ctx.check(res.exit == exit_for(want["verdict"]) and not res.timed_out,
              f"{L}: exit code {exit_for(want['verdict'])} follows the verdict {want['verdict']}", res.describe())
    keys = rig.keys()
    ctx.check(keys == scenario["expectedCalls"], f"{L}: the recorded argument vectors equal expectedCalls exactly (order, count)",
              {"recorded": keys, "expected": scenario["expectedCalls"]})
    ctx.check(not rig.violations(), f"{L}: no fake received an argument vector, environment or home outside the contract", rig.violations()[:4])
    probs = R.child_env_problems(rig.calls(), scenario)
    ctx.check(not probs, f"{L}: every child ran with only the allowlisted environment (executable.environment)", probs[:5])
    leaks = R.text_leaks(res, scenario)
    ctx.check(not leaks, f"{L}: no raw stdout or stderr of a child appears in any output (AU-054, AU-058)", leaks[:4])
    ctx.check(rig.leftovers() == [], f"{L}: the private HOME and XDG_CONFIG_HOME were removed (nothing left in the temporary tree)", rig.leftovers())
    ctx.check(rig.digests() == before, f"{L}: the root tree and the caller's home are unchanged", rig.digests())
    ctx.check(core.CANARY_RE.search(res.out + res.err) is None and ctx.tools.decoy not in res.out + res.err
              and all(ctx.tools.decoy not in json.dumps(c["env"]) for c in rig.calls()),
              f"{L}: the caller's decoy variable reaches no output and no child")
    limit = LIMITS.get(sid)
    if limit:
        ctx.check(limit - 0.7 <= res.elapsed <= limit + 6, f"{L}: the probe limit of {limit} seconds applies (ran {res.elapsed:.1f} s)", res.elapsed)
    return doc


def run_one(ctx: Ctx, sid: str, schema: dict, *, seconds: int | None = None, want: dict | None = None,
            args: list[str] | None = None, label: str | None = None):
    c = ctx.c
    scenario = c.scenario(sid)
    want = want if want is not None else c.expected(scenario)
    rig = make_rig(ctx, scenario, seconds=seconds, label=label)
    before = rig.digests()
    res = invoke(ctx, rig, args=args)
    doc = check_run(ctx, sid, rig.scenario, want, rig, res, before=before, schema=schema, label=label)
    return rig, res, doc, want


def reject_invalid(ctx: Ctx, schema: dict) -> None:
    d = ctx.c.spec / "fixtures/diagnostics/invalid"
    files = sorted(d.glob("x*.json")) if d.is_dir() else []
    ctx.check(len(files) == 7, "seven invalid diagnostics documents x01 to x07 exist", [f.name for f in files])
    for f in files:
        ctx.check(bool(schema_errors(json.loads(f.read_text()), schema)), f"{f.name} is rejected by the schema")


@journey("J-AU-06")
def j06(ctx: Ctx):
    """Container diagnostics from scenarios c01 to c26.

    Checks AU-052 (document, order, change nothing), AU-053 (client_missing, client_misconfigured, warnings),
    AU-054 (server-reachable, five causes, never the child's output), AU-055 (sink, source, alsa-route),
    AU-056 (verdict, diagnosis, exit code), AU-057 (skipped reasons) and AU-058 (JSON on stdout only, no escape
    sequence, no child output)."""
    schema = ctx.c.schema("audio-diagnostics")
    reject_invalid(ctx, schema)
    ids = ctx.c.scenario_ids("container")
    ctx.eq(len(ids), 26, "26 container scenarios c01 to c26 exist")
    for sid in ids:
        run_one(ctx, sid, schema)


# ---- J-AU-07 ------------------------------------------------------------------------------
def with_seconds(want: dict, n: int) -> dict:
    d = copy.deepcopy(want)
    for c in d["checks"]:
        if c["id"] == "input-level" and c.get("detail", {}).get("seconds") is not None:
            c["detail"]["seconds"] = n
    return d


def notice_before_parec(res: core.Result, rig: R.Rig, n: int) -> tuple[bool, str]:
    line = NOTICE.format(n=n).encode()
    hits = [t for t, l in res.stderr_lines if l.strip() == line]
    parec = [c["t"] for c in rig.calls() if c["name"] == "parec"]
    if len(hits) != 1:
        return False, f"the notice appears {len(hits)} times on standard error: {res.err[:300]!r}"
    if not parec:
        return False, "parec never started"
    return hits[0] <= parec[0], f"notice at {hits[0]:.3f}, parec started at {parec[0]:.3f}"


@journey("J-AU-07")
def j07(ctx: Ctx):
    """Consent and privacy of the output and input tests.

    Checks AU-060 (play only with --play, once, limit 10 s, output_failed), AU-061 (parec only with --input-test,
    --seconds 1 to 5, only after server, source and default source passed, notice before recording, SIGTERM then
    SIGKILL, input_failed), AU-062 (peak class from raw bytes, nothing stored or printed), AU-064 (the shipped
    build is not used here; J-AU-12) and AU-092 (the audio canary is found nowhere)."""
    schema = ctx.c.schema("audio-diagnostics")
    secrets_ = [ctx.tools.marker]
    # without a test flag nothing plays and nothing records
    rig, res, _doc, _ = run_one(ctx, "c01-ready", schema, label="no-flags")
    ctx.check(not [c for c in rig.calls() if c["name"] in ("play", "parec")], "without --play and --input-test neither play nor parec starts (AU-060, AU-061)")
    ctx.check(res.err.count("microphone") == 0, "no microphone notice without --input-test")
    for sid in ("c11-play-ok", "c12-play-fail", "c22-play-timeout"):
        rig, res, doc, _ = run_one(ctx, sid, schema)
        plays = [c["argv"] for c in rig.calls() if c["name"] == "play"]
        ctx.eq(plays, [["play", "-q", "-n", "synth", "0.5", "sine", "440"]], f"{sid}: play runs once with the stated arguments (AU-060)")
        ctx.check(not [c for c in rig.calls() if c["name"] == "parec"], f"{sid}: parec does not run without --input-test")
    for sid in ("c13-input-signal", "c14-input-silent", "c15-no-source", "c16-default-source-monitor", "c23-parec-fail", "c24-parec-timeout"):
        n = 2
        rig, res, doc, want = run_one(ctx, sid, schema)
        parec = [c for c in rig.calls() if c["name"] == "parec"]
        skip = sid in ("c15-no-source", "c16-default-source-monitor")
        if skip:
            ctx.check(not parec, f"{sid}: parec does not start (source or default source test failed; skipped prerequisite_failed)")
            ctx.check(res.err.count("reading the microphone") == 0, f"{sid}: no notice, because nothing is read (R-A6)")
            continue
        ctx.eq([c["argv"] for c in parec], [R.PAREC_VECTOR], f"{sid}: parec runs once with the stated vector (AU-061)")
        ok, why = notice_before_parec(res, rig, n)
        ctx.check(ok, f"{sid}: the notice line is on standard error before parec starts", why)
        ctx.check(NOTICE.format(n=n) not in res.out, f"{sid}: the notice is not part of the document")
        st = rig.sigterms()
        if sid != "c23-parec-fail":  # a parec that exits by itself is never sent a signal
            ctx.check(len(st) == 1 and n - 0.6 <= st[0]["afterStart"] <= n + 1.6, f"{sid}: SIGTERM ends parec after {n} seconds", st)
        else:
            ctx.check(not st, f"{sid}: a parec that exited by itself is sent no signal", st)
        if sid == "c24-parec-timeout":
            ctx.check(n + 1.0 <= res.elapsed <= n + 9, f"{sid}: SIGKILL follows 2 seconds after SIGTERM (ran {res.elapsed:.1f} s)", res.elapsed)
        if doc is not None:
            ctx.check(doc["optionalTests"] == {"play": False, "inputTest": True}, f"{sid}: optionalTests.inputTest is true")
    # --seconds 1 and 5, the class from the raw bytes, a spare marker scan
    for n in (1, 5):
        sid = "c13-input-signal"
        rig, res, doc, want = run_one(ctx, sid, schema, seconds=n, want=with_seconds(ctx.c.expected(ctx.c.scenario(sid)), n), label=f"{sid}-seconds-{n}")
        ok, why = notice_before_parec(res, rig, n)
        ctx.check(ok, f"--seconds {n}: the notice names {n} seconds and precedes parec", why)
        st = rig.sigterms()
        ctx.check(len(st) == 1 and n - 0.6 <= st[0]["afterStart"] <= n + 1.6, f"--seconds {n}: SIGTERM after {n} seconds", st)
    # usage errors: 0 and 6, and no test without the flag
    for bad in ("0", "6"):
        scenario = ctx.c.scenario("c13-input-signal")
        rig = make_rig(ctx, scenario, label=f"seconds-{bad}")
        res = invoke(ctx, rig, args=["--input-test", "--seconds", bad], extra=[])
        ctx.check(res.exit == 2 and rig.keys() == [] and "reading the microphone" not in res.err,
                  f"--seconds {bad} is a usage error: exit 2, no child, no notice", res.describe())
    scenario = ctx.c.scenario("c13-input-signal")
    rig = make_rig(ctx, scenario, label="no-input-flag")
    res = invoke(ctx, rig, args=[])
    doc = parse_doc(res)
    ctx.check(doc is not None and not [c for c in rig.calls() if c["name"] == "parec"] and "microphone" not in res.err
              and [c for c in doc["checks"] if c["id"] == "input-level"][0].get("reason") == "not_requested",
              "c13 without --input-test: input-level skipped not_requested, no parec, no notice", res.describe())
    # privacy: raw bytes reduced in memory, nothing stored (AU-062, AU-092)
    for sid in ("c13-input-signal", "c14-input-silent"):
        rig = make_rig(ctx, ctx.c.scenario(sid), label=f"{sid}-privacy")
        before = rig.digests()
        res = invoke(ctx, rig)
        found = scan_bytes(res.stdout + res.stderr, secrets_)
        for part in ("root", "caller_home", "tmp", "cwd"):
            root = getattr(rig, part)
            found += [f"{part}/{h}" for h in scan_tree(root, secrets_)]
        ctx.check(not found, f"{sid}: the audio canary marker appears in no output and no file", found[:4])
        ctx.check(rig.digests() == before and rig.leftovers() == [], f"{sid}: no file was created or changed")
        peak = [c for c in parse_doc(res)["checks"] if c["id"] == "input-level"][0]["detail"]["peak"]
        ctx.eq(peak, "signal" if sid.startswith("c13") else "silent", f"{sid}: the class comes from the raw bytes (peak 18342 or 0)")


# ---- J-AU-08 and J-AU-09 ------------------------------------------------------------------
# What the journey text says for the host scenarios, independent of the goldens: (verdict, class).
HOST_EXPECT = {
    "h01-ready-linux": ("ready", "none"), "h02-container-refused": ("incomplete", "host_scope_refused"),
    "h03-no-pactl": ("not_ready", "host_tools_missing"), "h04-server-down": ("not_ready", "server_not_running"),
    "h05-module-missing": ("not_ready", "tcp_module_missing"), "h06-open-anonymous": ("not_ready", "exposure_open"),
    "h07-broad-acl": ("ready_with_warnings", "none"), "h08-cookie-only": ("ready_with_warnings", "none"),
    "h09-wrong-port": ("ready_with_warnings", "none"), "h10-not-listening": ("not_ready", "port_not_listening"),
    "h11-loopback-only": ("ready_with_warnings", "none"), "h12-no-listen-tool": ("incomplete", "none"),
    "h13-macos-ready": ("ready", "none"), "h14-macos-no-autostart": ("ready_with_warnings", "none"),
    "h15-pipewire": ("ready", "none"), "h16-socket-ready": ("ready", "none"), "h17-socket-missing": ("not_ready", "socket_missing"),
    "h18-port-flag": ("ready", "none"), "h19-server-down-no-socket": ("not_ready", "server_not_running"),
    "h20-two-modules-one-open": ("not_ready", "exposure_open"), "h21-anonymous-true": ("not_ready", "exposure_open"),
    "h22-ipv6-open": ("not_ready", "exposure_open"), "h23-ipv6-broad": ("ready_with_warnings", "none"),
    "h24-macos-module-missing": ("not_ready", "tcp_module_missing"), "h25-macos-server-down": ("not_ready", "server_not_running"),
    "h26-macos-acl-refuses": ("not_ready", "acl_refuses_loopback"), "h27-macos-no-pgrep": ("incomplete", "none"),
    "h28-linux-no-runtime-dir": ("incomplete", "none"),
}
# (check id, status, reason or detail member) the journey text names explicitly
HOST_CHECK = {
    "h06-open-anonymous": ("tcp-exposure", "fail", ("acl", "open")), "h07-broad-acl": ("tcp-exposure", "warn", ("acl", "broad")),
    "h08-cookie-only": ("tcp-exposure", "warn", ("acl", "cookie_only")), "h01-ready-linux": ("tcp-exposure", "pass", ("acl", "scoped")),
    "h20-two-modules-one-open": ("tcp-exposure", "fail", ("acl", "open")), "h21-anonymous-true": ("tcp-exposure", "fail", ("acl", "open")),
    "h22-ipv6-open": ("tcp-exposure", "fail", ("acl", "open")), "h23-ipv6-broad": ("tcp-exposure", "warn", ("acl", "broad")),
    "h11-loopback-only": ("tcp-listening", "warn", ("bind", "loopback")), "h12-no-listen-tool": ("tcp-listening", "skipped", "command_absent"),
    "h15-pipewire": ("persistence", "skipped", "not_applicable"), "h27-macos-no-pgrep": ("server-running", "skipped", "command_absent"),
    "h28-linux-no-runtime-dir": ("server-running", "skipped", "prerequisite_failed"), "h14-macos-no-autostart": ("autostart", "warn", None),
    "h13-macos-ready": ("autostart", "pass", None), "h09-wrong-port": ("tcp-module", "warn", ("port", 4799)),
}


def host_run_all(ctx: Ctx):
    """Run every host scenario once and keep the results (J-AU-08 and J-AU-09 share them)."""
    out = {}
    for sid in ctx.c.scenario_ids("host"):
        scenario = ctx.c.scenario(sid)
        rig = make_rig(ctx, scenario, label=sid)
        # J-AU-09: the home tree is hashed before and after
        before = rig.digests()
        res = invoke(ctx, rig)
        out[sid] = (scenario, rig, res, before)
    return out


@journey("J-AU-08")
def j08(ctx: Ctx):
    """Host diagnostics from scenarios h01 to h28.

    Checks AU-057, AU-070 (container refusal), AU-072 (route, port), AU-073 (pactl-present, server-running,
    macOS), AU-074 (tcp-module), AU-075 (exposure classes), AU-076 (tcp-listening), AU-077 (persistence,
    autostart, loopback-connect) and AU-078 (never ready while a required check is skipped)."""
    schema = ctx.c.schema("audio-diagnostics")
    ids = ctx.c.scenario_ids("host")
    ctx.eq(len(ids), 28, "28 host scenarios h01 to h28 exist")
    runs = {}
    for sid in ids:
        scenario = ctx.c.scenario(sid)
        want = ctx.c.expected(scenario)
        rig = make_rig(ctx, scenario, label=sid)
        before = rig.digests()
        res = invoke(ctx, rig)
        doc = check_run(ctx, sid, rig.scenario, want, rig, res, before=before, schema=schema)
        runs[sid] = rig
        if doc is None:
            continue
        verdict, cls = HOST_EXPECT.get(sid, (None, None))
        ctx.check((doc["verdict"], doc["diagnosis"]["class"]) == (verdict, cls), f"{sid}: verdict {verdict}, diagnosis {cls} (journey text)",
                  (doc["verdict"], doc["diagnosis"]["class"]))
        named = HOST_CHECK.get(sid)
        if named:
            cid, status, how = named
            got = [c for c in doc["checks"] if c["id"] == cid]
            good = bool(got) and got[0]["status"] == status
            if good and isinstance(how, tuple):
                good = got[0].get("detail", {}).get(how[0]) == how[1]
            elif good and isinstance(how, str):
                good = got[0].get("reason") == how
            ctx.check(good, f"{sid}: {cid} is {status}" + (f" ({how})" if how else ""), got)
        # AU-078: a skipped required check is never reported as passed, and ready needs every required check passed
        req = [c for c in doc["checks"] if c["required"]]
        if doc["verdict"] == "ready":
            ctx.check(all(c["status"] in ("pass", "warn") for c in req) and not any(c["status"] == "fail" for c in doc["checks"]),
                      f"{sid}: ready only where every required check passed (AU-078)", [c for c in req if c["status"] not in ("pass", "warn")])
        if any(c["status"] == "skipped" for c in req):
            ctx.check(doc["verdict"] in ("incomplete", "not_ready"), f"{sid}: a skipped required check never gives ready (AU-078)", doc["verdict"])
        if scenario["inContainer"]:
            ctx.check(rig.calls() == [] and all(c["status"] == "skipped" and c.get("reason") == "not_authorized" for c in doc["checks"])
                      and doc["verdict"] == "incomplete" and res.exit == 3, f"{sid}: in a container no probe runs, every check is skipped not_authorized, exit 3 (AU-070)")
    if "h19-server-down-no-socket" in runs:
        ctx.eq(runs["h19-server-down-no-socket"].keys(), [], "h19: with the Linux socket absent server-running fails without any call (AU-073)")


def allowed_vectors(port: int) -> list[list[str]]:
    return [["pactl", "info"], ["pactl", "list", "short", "modules"], ["ss", "-ltnH"],
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], ["launchctl", "list"], ["pgrep", "-x", "pulseaudio"]]


def parse_strace(text: str, fakebin: str = "") -> dict:
    """Events of the product and of its children. Once a process has executed a fake probe from `fakebin`, the rest of
    that process (the fake's interpreter and its own files) is the rig, not the product, and is not recorded."""
    opens, execs, connects = [], [], []
    rig_pids = set()
    for ln in text.splitlines():
        pm = re.match(r"^(\d+)\s+", ln)
        pid = pm.group(1) if pm else ""
        ln = re.sub(r"^\d+\s+", "", ln)
        if pid in rig_pids:
            continue
        m = re.match(r'(?:openat|open)\((?:AT_FDCWD, )?"([^"]*)", ([^)]*)\)\s+= (-?\d+)', ln)
        if m:
            if int(m.group(3)) >= 0 and "O_DIRECTORY" not in m.group(2):
                opens.append(m.group(1))
            continue
        m = re.match(r'execve\("([^"]*)"', ln)
        if m:
            execs.append(m.group(1))
            if fakebin and m.group(1).startswith(fakebin):
                rig_pids.add(pid)
            continue
        m = re.match(r"connect\(\d+, \{sa_family=(AF_\w+)", ln)
        if m:
            connects.append(ln)
    return {"opens": opens, "execs": execs, "connects": connects}


# File-changing system calls: the legacy and the *at forms (linux/arm64 has only the *at forms; Go, glibc and
# coreutils use them on every architecture). `symlink*` changes only its last path (the link), the others every path.
_WRITE_CALLS = {"creat", "mkdir", "mkdirat", "rename", "renameat", "renameat2", "unlink", "unlinkat", "rmdir", "symlink", "symlinkat",
                "link", "linkat", "chmod", "fchmodat", "fchmodat2", "chown", "lchown", "fchownat", "truncate", "utimensat", "mknod", "mknodat"}
WRITE_TRACE = "trace=%file,%process,connect"
_STR = r'"((?:[^"\\]|\\.)*)"'


def parse_writes(text: str, allowed: tuple[str, ...], ignore: tuple[str, ...] = ()) -> list[str]:
    """Calls of a strace log that create or change a file outside `allowed` (prefixes), successful ones only (pure)."""
    out = []
    for ln in text.splitlines():
        ln = re.sub(r"^\d+\s+", "", ln)
        m = re.match(r"(\w+)\((.*)\)\s+= (-?\d+|\?)", ln)
        if not m or m.group(3) in ("?",) or int(m.group(3)) < 0:
            continue
        name, args = m.group(1), m.group(2)
        paths = re.findall(_STR, args)
        if name in ("open", "openat", "openat2"):
            if paths and re.search(r"O_CREAT|O_WRONLY|O_RDWR|O_TRUNC", args) and not paths[0].startswith(("/dev/", "/proc/") + ignore):
                targets = [paths[0]]
            else:
                targets = []
        elif name in _WRITE_CALLS and paths:
            targets = paths[-1:] if name in ("symlink", "symlinkat") else paths
        else:
            targets = []
        for t in targets:
            if not t.startswith(allowed):
                out.append(f"{name} {t}")
    return out


def foreign_connects(connects: list[str], allowed_unix: tuple[str, ...]) -> list[str]:
    """connect calls of the product itself: any AF_INET/AF_INET6, and an AF_UNIX path outside `allowed_unix` (pure)."""
    bad = []
    for ln in connects:
        m = re.search(r'sun_path="([^"]*)"', ln)
        if "AF_UNIX" in ln and m and m.group(1).startswith(allowed_unix):
            continue
        bad.append(ln.strip()[:160])
    return bad


SYSTEM_PREFIXES = ("/proc/", "/sys/", "/dev/", "/usr/lib/", "/lib/", "/lib64/", "/usr/lib64/", "/etc/ld.so", "/etc/localtime",
                   "/etc/passwd", "/etc/nsswitch.conf", "/etc/group", "/usr/share/zoneinfo/", "/etc/ld-")


@journey("J-AU-09")
def j09(ctx: Ctx):
    """Host probes are read-only.

    Checks AU-063 (no shell, the environment of executable.environment, private HOME), AU-071 (only the probes
    of hostProbes, 5 seconds, files within hostProbes.files), AU-079 (home tree unchanged, no server started,
    no forbidden verb) and AU-090 (no host service is touched)."""
    iface = ctx.c.interfaces
    probes = iface["hostProbes"]
    ctx.eq(probes["argv"], [["pactl", "info"], ["pactl", "list", "short", "modules"], ["ss", "-ltnH"],
                            ["lsof", "-nP", "-iTCP:<port>", "-sTCP:LISTEN"], ["launchctl", "list"], ["pgrep", "-x", "pulseaudio"]],
           "the contract's probe list is the one this journey checks against")
    forbidden = set(probes["forbiddenVerbs"])
    runs = host_run_all(ctx)
    ctx.check(len(runs) == 28, "all 28 host scenarios ran", len(runs))
    for sid, (scenario, rig, res, before) in runs.items():
        port = scenario["flags"].get("port", 4714)
        ok_vectors = allowed_vectors(port)
        for c in rig.calls():
            ctx.check(c["argv"] in ok_vectors, f"{sid}: {c['key']} is one of hostProbes.argv (no other vector)", c["argv"])
            ctx.check(not (set(c["argv"][1:]) & forbidden), f"{sid}: {c['key']} contains no forbidden verb", c["argv"])
            ctx.check(c["name"] not in ("sh", "bash", "dash", "env"), f"{sid}: no shell is started")
            if c["name"] == "pactl":
                srv = c["env"].get("PULSE_SERVER")
                ctx.check(bool(srv), f"{sid}: {c['key']} names the server explicitly, so libpulse starts none", c["env"])
        probs = R.child_env_problems(rig.calls(), scenario)
        ctx.check(not probs, f"{sid}: private HOME and the allowlisted environment (AU-063)", probs[:4])
        viol = [v for v in rig.violations() if v["kind"] in ("home", "autospawn", "unscripted")]
        ctx.check(not viol, f"{sid}: no fake server was started, every HOME was a fresh private directory", viol[:3])
        ctx.check(rig.digests() == before, f"{sid}: the home tree hash is unchanged (AU-079)")
        ctx.check(res.elapsed < 30, f"{sid}: finished within the probe limits (ran {res.elapsed:.1f} s)", res.elapsed)
    # the files aibox-audio host reads (hostProbes.files) are observed under strace with one scenario per platform
    if not ctx.tools.strace:
        ctx.missing("strace", "J-AU-09 observes the files `aibox-audio host check` reads; install strace in the gate image")
        return
    allowed = ("/home/tester/.config/pulse/default.pa", "/etc/pulse/default.pa", "/opt/homebrew/etc/pulse/default.pa",
               "/usr/local/etc/pulse/default.pa", "/run/user/1000/pulse/native", "/.dockerenv", "/run/.containerenv")
    for sid in ("h01-ready-linux", "h13-macos-ready", "h16-socket-ready", "h02-container-refused"):
        scenario = ctx.c.scenario(sid)
        rig = make_rig(ctx, scenario, label=f"{sid}-strace")
        log = rig.dir / "strace.log"
        res = invoke(ctx, rig, wrapper=[ctx.tools.strace, "-f", "-qq", "-e", "trace=openat,open,execve,connect", "-o", str(log), "--"])
        info = parse_strace(log.read_text() if log.exists() else "", str(rig.fakebin))
        root = str(rig.root)
        reads = [p[len(root):] if p.startswith(root) else p for p in info["opens"]]
        stray = [p for p in reads if not (p.startswith(SYSTEM_PREFIXES) or p in allowed or p.startswith(str(rig.tmp)) or p.startswith(str(rig.fakebin))
                                          or p == ctx.tools.aibox_audio_test or p.startswith(str(rig.rundir)) or p == "/dev/null")]
        ctx.check(not stray, f"{sid}: files opened are within hostProbes.files (and the system libraries)", stray[:6])
        net = foreign_connects(info["connects"], (str(rig.dir),))
        ctx.check(not net, f"{sid}: no connection of its own, network or other (AU-063)", net[:3])
        ex = [e for e in info["execs"] if e != ctx.tools.aibox_audio_test]
        ctx.check(all(e.startswith(str(rig.fakebin)) for e in ex), f"{sid}: every process started is a fake probe, none a shell", ex[:6])


@journey("J-AU-12")
def j12(ctx: Ctx):
    """Executable, output channels and delivery.

    Checks AU-050 (commands, --version, exit codes), AU-051 (delivery paths), AU-052 and AU-056 (documents
    and exit codes), AU-058 (channels), AU-059 (the Feature that delivers the helper), AU-063 (no listener,
    no dial) and AU-064 (the shipped build rejects --test-* flags and ignores AIBOX_AUDIO_* variables)."""
    shipped = ctx.audio()
    test = ctx.audio_test()
    base = ctx.tmp("exe")
    env = {"PATH": str(base), "HOME": str(base), "LANG": "C"}
    r = run([shipped, "--version"], env=env, cwd=base)
    ctx.check(r.exit == 0 and re.fullmatch(r"aibox-audio \S+\n", r.out) is not None and r.err == "",
              "aibox-audio --version prints one line `aibox-audio <version>` and exits 0", r.describe())
    version = r.out.split()[1] if r.exit == 0 and r.out.split()[1:] else None
    ctx.check(version is not None and version == "1.0.0", "the version is 1.0.0, the Feature version (AU-059)", r.out)
    # usage errors (exit 2) and the command set
    cases = [(["frobnicate"], "an unknown command"), (["check", "--bogus"], "an unknown option of check"),
             (["host", "check", "--port", "1023"], "--port 1023 (below 1024)"), (["host", "check", "--port", "65536"], "--port 65536"),
             (["host", "check", "--route", "udp"], "--route udp"), (["check", "--format", "xml"], "--format xml"),
             (["host", "plan", "--target", "T99"], "an unknown target"), (["host", "plan"], "host plan without --target"),
             (["check", "--seconds", "6"], "--seconds 6"), (["host", "check", "--test-root", str(base)], "a --test-root flag on the shipped build"),
             (["check", "--test-root", str(base)], "--test-root on `check` of the shipped build"), (["--test-platform", "darwin", "check"], "--test-platform on the shipped build")]
    for argv, what in cases:
        r = run([shipped] + argv, env=env, cwd=base, timeout=30)
        ctx.check(r.exit == 2 and r.err.strip() != "" and "\x1b" not in r.err, f"{what}: exit 2 with a diagnostic on standard error", r.describe())
    # release build ignores the AIBOX_AUDIO_* variables (the real root is read: nothing of the fake tree is visible)
    scenario = ctx.c.scenario("c01-ready")
    rig = make_rig(ctx, scenario, label="release-ignores-env")
    seam_env = {"AIBOX_AUDIO_TEST_ROOT": str(rig.root), "AIBOX_AUDIO_TEST_TTY": "/dev/null", "AIBOX_AUDIO_ROOT": str(rig.root)}
    sub = R.subcommand(scenario)
    r = run([shipped] + sub + ["--format", "json"], env={**rig.env(ctx.tools), **seam_env, "PATH": str(rig.fakebin)}, cwd=rig.cwd, timeout=60)
    doc = parse_doc(r)
    cbs = [c for c in (doc or {}).get("checks", []) if c["id"] == "client-binaries"]
    import glob
    real_plugin = bool(glob.glob("/usr/lib/*/alsa-lib/libasound_module_pcm_pulse.so"))
    got_missing = (cbs[0].get("detail") or {}).get("missing", []) if cbs else None
    ctx.check(doc is not None and cbs and (("alsa-plugin" in got_missing) != real_plugin),
              "the release build ignores AIBOX_AUDIO_TEST_ROOT, AIBOX_AUDIO_TEST_TTY and AIBOX_AUDIO_ROOT: the plugin of the fake tree is not seen (AU-064)", r.describe())
    ctx.check(rig.digests()["root"] == core.tree_digest(rig.root), "nothing in the fake tree changes")
    # the test build accepts the seams
    rig = make_rig(ctx, scenario, label="test-accepts-seam")
    r = invoke(ctx, rig)
    ctx.check(r.exit == 0 and parse_doc(r) is not None, "aibox-audio-test accepts --test-root and reads the fake tree (AU-064)", r.describe())
    # channels: json on stdout only, human on stdout; exit codes
    for sid, fmt in (("c01-ready", "json"), ("c06-refused", "json"), ("c15-no-source", "json")):
        scenario = ctx.c.scenario(sid)
        rig = make_rig(ctx, scenario, label=f"channels-{sid}")
        r = invoke(ctx, rig, fmt=fmt)
        want = ctx.c.expected(scenario)
        ctx.check(r.exit == exit_for(want["verdict"]), f"{sid}: exit code {exit_for(want['verdict'])} for {want['verdict']} (AU-056)", r.describe())
        ctx.check(parse_doc(r) is not None and "\x1b" not in r.out and "\x1b" not in r.err, f"{sid}: with --format json standard output is one document, no control sequence (AU-058)", r.describe())
    scenario = ctx.c.scenario("c06-refused")
    rig = make_rig(ctx, scenario, label="human")
    r = invoke(ctx, rig, fmt="human")
    want = ctx.c.expected(scenario)
    ctx.check(r.exit == 1 and want["verdict"] in r.out and want["diagnosis"]["class"] in r.out
              and all(c["id"] in r.out for c in want["checks"]), "the human form carries the verdict, the diagnosis and every check (AU-052)", r.describe())
    rig = make_rig(ctx, scenario, label="default-format")
    r = invoke(ctx, rig, fmt=None)
    ctx.check(parse_doc(r) is None and want["verdict"] in r.out, "the default format of `check` is human, not JSON (executable.commands)", r.describe())
    # host check and host plan options; no listener and no dial (AU-063): a plan runs with no network and no child
    scenario = ctx.c.scenario("h01-ready-linux")
    rig = make_rig(ctx, scenario, label="host-options")
    r = invoke(ctx, rig, args=["--route", "tcp", "--port", "4714"])
    ctx.check(r.exit == 0 and parse_doc(r) is not None, "host check accepts --route and --port", r.describe())
    r = run([shipped, "host", "plan", "--target", "T04", "--server", "pulseaudio", "--route", "tcp", "--port", "4714", "--format", "json"],
            env=env, cwd=base, timeout=30)
    ctx.check(r.exit == 0 and parse_doc(r) is not None, "host plan accepts --target, --server, --route, --port and --format", r.describe())
    # delivery: audio/diagnostics ships the helper, audio/voice does not (AU-051, AU-059)
    repo = ctx.tools.repo
    diag = repo / "features/src/audio/diagnostics"
    voice = repo / "features/src/audio/voice"
    if not (diag / "devcontainer-feature.json").is_file():
        ctx.missing("features/src/audio/diagnostics/devcontainer-feature.json", "the Feature that delivers the container copy (AU-051)")
    else:
        meta = json.loads((diag / "devcontainer-feature.json").read_text())
        ctx.check(meta.get("id") == "diagnostics" and meta.get("version") == "1.0.0", "the Feature audio/diagnostics has id diagnostics and version 1.0.0 (AU-059)", meta.get("id"))
        text = "\n".join(p.read_text(errors="replace") for p in diag.rglob("*.sh"))
        # the installer may call a shared library function that fixes /usr/local/bin (af_install_bin SOURCE aibox-audio)
        installs = "/usr/local/bin/aibox-audio" in text or (re.search(r"af_install_bin\s+\S+\s+aibox-audio\b", text) and "$AF_ROOT/usr/local/bin/$2" in text)
        ctx.check(bool(installs), "its installer installs /usr/local/bin/aibox-audio (AU-051)")
    vtext = "\n".join(p.read_text(errors="replace") for p in voice.rglob("*") if p.is_file())
    ctx.check("aibox-audio" not in vtext, "the Feature audio/voice carries no aibox-audio (AU-051)")
    ctx.note("hostAsset", "the host copy is a release asset with a digest (V1-23); its absence before V1-23 is not tested here (R-A9)")


@journey("J-AU-15")
def j15(ctx: Ctx):
    """Degradation and scope refusal.

    Checks AU-070 (host check refuses inside a container, exit 3, no probe) and AU-094 (a missing host bridge
    degrades audio only: nothing in the recipes or the example waits on the server; a check without a server
    answers within 10 seconds)."""
    repo = ctx.tools.repo
    fixtures = ctx.c.spec / "fixtures/recipes"
    files = [fixtures / f"{r}.json" for r in ctx.c.interfaces["recipes"]]
    ex = repo / "examples/audio/.devcontainer/devcontainer.json"
    for f in files:
        d = json.loads(f.read_text())["devcontainer"]
        ctx.check(not any(k.endswith("Command") for k in d) and "aibox-audio" not in json.dumps(d), f"{f.stem}: no lifecycle command and no call of aibox-audio")
    if not ex.is_file():
        ctx.missing("examples/audio/.devcontainer/devcontainer.json", "the example of AU-017")
    else:
        from .j_repo import read_jsonc
        d = read_jsonc(ex.read_text())
        ctx.check(not [k for k in d if k.endswith("Command")] and "aibox-audio" not in json.dumps(d),
                  "examples/audio has no lifecycle command and no call of aibox-audio (AU-094)", [k for k in d if k.endswith("Command")])
    # (b) no PULSE_SERVER, no server: a container check without any server
    scenario = ctx.c.scenario("c04-env-unset")
    rig = make_rig(ctx, scenario, label="no-server")
    before = rig.digests()
    r = invoke(ctx, rig)
    doc = parse_doc(r)
    ctx.check(doc is not None and doc["verdict"] == "not_ready" and doc["diagnosis"]["class"] in ("client_misconfigured", "client_missing")
              and r.exit == 1 and r.elapsed < 10, "without PULSE_SERVER and a server: not_ready, client_misconfigured or client_missing, exit 1, within 10 seconds", r.describe())
    ctx.check(rig.digests() == before and rig.leftovers() == [], "nothing else changes")
    # (c) host check in a container
    scenario = ctx.c.scenario("h02-container-refused")
    rig = make_rig(ctx, scenario, label="container-refusal")
    r = invoke(ctx, rig)
    doc = parse_doc(r)
    ctx.check(r.exit == 3 and doc is not None and doc["diagnosis"]["class"] == "host_scope_refused" and rig.calls() == [],
              "`host check` in a container: exit 3, host_scope_refused, no probe (AU-070)", r.describe())
    # the same through /run/.containerenv
    rig = make_rig(ctx, ctx.c.scenario("h01-ready-linux"), label="containerenv")
    core.write(rig.root / "run/.containerenv", "")
    r = invoke(ctx, rig)
    doc = parse_doc(r)
    ctx.check(r.exit == 3 and doc is not None and doc["diagnosis"]["class"] == "host_scope_refused" and rig.calls() == [],
              "/run/.containerenv also means a container (AU-070)", r.describe())
