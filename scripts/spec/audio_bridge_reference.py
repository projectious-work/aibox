"""Reference model for audio-bridge@v1 (non-normative).

It implements the rules of docs/specs/audio-bridge/v1/interfaces.json (`inspection`,
`diagnostics.container`, `diagnostics.host`) so that the golden fixtures are
derived, not hand-written. The Go implementation of V1-14 is checked against
the same fixtures. The rules, not this file, are the contract.
"""
import json
import re

REGISTRY_PREFIX = "ghcr.io/projectious-work/aibox-features/"
FEATURE_RE = re.compile(r"^ghcr\.io/projectious-work/aibox-features/audio/voice(?:[:@].+)?$")
DIAG_RE = re.compile(r"^ghcr\.io/projectious-work/aibox-features/audio/diagnostics(?:[:@].+)?$")
LOCAL_HOSTS = {"host.docker.internal", "host.containers.internal", "localhost", "127.0.0.1", "[::1]"}
CALLS = []
TRUE_VALUES = {"1", "true", "yes", "on"}
PREREQUISITES = {
    "tcp": ["host-pulse-server", "host-tcp-listener", "host-acl-scoped", "engine-reaches-host", "host-audio-permission"],
    "socket": ["host-pulse-server", "host-socket-present", "container-uid-matches-host", "host-audio-permission"],
    "none": ["bridge-declaration"],
    "unrecognized": ["bridge-declaration"],
}


def strip_jsonc(text: str) -> str:
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            i = text.index("*/", i) + 1
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse_server(value):
    """Return (route, host, port, unix_path) for a PULSE_SERVER value."""
    if value is None:
        return "none", None, None, None
    m = re.fullmatch(r"tcp[46]?:((?:[A-Za-z0-9.-]{1,253})|(?:\[[0-9A-Fa-f:]{2,45}\]))(?::([0-9]{1,5}))?", value)
    if m and (m.group(2) is None or 1 <= int(m.group(2)) <= 65535):
        return "tcp", m.group(1), int(m.group(2) or 4713), None
    m = re.fullmatch(r"unix:(/[^\s,]{1,4000})", value)
    if m:
        return "socket", None, None, m.group(1)
    return "unrecognized", None, None, None


def _mounts(doc):
    out = []
    for m in doc.get("mounts") or []:
        if isinstance(m, str):
            kv = dict(p.split("=", 1) if "=" in p else (p, "") for p in m.split(","))
            out.append({"source": kv.get("source") or kv.get("src") or "", "target": kv.get("target") or kv.get("dst") or kv.get("destination") or ""})
        elif isinstance(m, dict):
            out.append({"source": str(m.get("source", "")), "target": str(m.get("target", ""))})
    return out


def inspect(doc: dict):
    """The value of the configuration entry `devcontainer.audio`, or None."""
    features = doc.get("features") or {}
    feature = next((k for k in sorted(features) if FEATURE_RE.match(k)), None)
    env = doc.get("containerEnv") or {}
    server = env.get("PULSE_SERVER") if isinstance(env.get("PULSE_SERVER"), str) else None
    mounts = _mounts(doc)
    socket_target = next((m["target"] for m in mounts if m["target"].endswith("/pulse/native") or m["target"].endswith("/pulse")), None)
    runtime = next((k for k in sorted(features) if DIAG_RE.match(k)), None)
    alsa = any(m["target"] == "/etc/asound.conf" for m in mounts)
    helper_only = feature is None and runtime is not None
    if feature is None and runtime is None and server is None and socket_target is None and not alsa:
        return None
    route, host, port, unix_path = parse_server(server)
    if route == "none" and socket_target is not None:
        route = "socket"
    run_args = [a for a in (doc.get("runArgs") or []) if isinstance(a, str)]
    alias = "--add-host=host.docker.internal:host-gateway" in run_args
    ports = doc.get("portsAttributes") or {}
    ignored = None
    if route == "tcp":
        ignored = isinstance(ports.get(str(port)), dict) and ports[str(port)].get("onAutoForward") == "ignore"
    findings = set()
    bridge = route in ("tcp", "socket", "unrecognized")
    if feature and not bridge:
        findings.add("client_without_bridge")
    if feature and not runtime:
        findings.add("diagnostics_helper_absent")
    if bridge and not feature:
        findings.add("bridge_without_client")
    if helper_only:
        findings.add("helper_without_client")
    if route in ("tcp", "socket"):
        findings.add("bridge_exposes_input")
    if route == "unrecognized":
        findings.add("server_unrecognized")
    if route == "tcp":
        if host not in LOCAL_HOSTS:
            findings.add("server_remote")
        if host == "host.docker.internal" and not alias:
            findings.add("host_alias_needs_add_host")
        if not ignored:
            findings.add("port_forward_not_ignored")
    if route == "socket":
        if server is None:
            findings.add("server_unset")
        if socket_target is None or (unix_path is not None and unix_path not in (socket_target, socket_target + "/native")):
            findings.add("socket_path_mismatch")
    if (feature or bridge) and not alsa:
        findings.add("alsa_config_missing")
    if bridge and env.get("AUDIODRIVER") != "pulseaudio":
        findings.add("audio_driver_unset")
    return {
        "client": {"feature": feature, "helperFeature": runtime},
        "bridge": {
            "route": route,
            "server": server if route in ("tcp", "socket") else None,
            "host": host,
            "port": port,
            "hostGatewayAlias": alias,
            "portForwardIgnored": ignored,
            "socketMount": socket_target is not None,
            "alsaConfig": alsa,
        },
        "prerequisites": PREREQUISITES[route],
        "findings": sorted(findings),
    }


# ---------------------------------------------------------------- diagnostics

CAUSES = [("access denied", "access_denied"), ("connection refused", "connection_refused"),
          ("name or service not known", "name_not_resolved"), ("failed to look up", "name_not_resolved"),
          ("temporary failure in name resolution", "name_not_resolved"), ("no such file", "socket_missing"),
          ("connection terminated", "connection_terminated")]
CONTAINER_BINARIES = ["pactl", "parec", "sox", "play"]


def classify_cause(probe):
    if probe.get("timedOut"):
        return "timeout"
    err = probe.get("stderr", "").lower()
    return next((c for needle, c in CAUSES if needle in err), "unknown")


def _flavor(stdout):
    return "pipewire" if "on pipewire" in stdout.lower() else "pulseaudio"


def _check(cid, status, required, reason=None, detail=None, cls=None):
    c = {"id": cid, "status": status, "required": required}
    if reason:
        c["reason"] = reason
    if detail:
        c["detail"] = detail
    if cls:
        c["_class"] = cls
    return c


def _finish(scope, route, checks, optional):
    requested = {i for i, k in (("output-play", "play"), ("input-level", "inputTest")) if optional.get(k)}
    diagnosis = {"class": "none", "cause": None}
    for c in checks:
        cls = c.pop("_class", None)
        if c["status"] == "fail" and diagnosis["class"] == "none":
            diagnosis = {"class": cls, "cause": (c.get("detail") or {}).get("cause")}
    st = [c["status"] for c in checks]
    req = [c for c in checks if c["required"]]
    if any(c["status"] == "fail" for c in checks):
        verdict = "not_ready"
    elif any(c["status"] == "skipped" for c in checks if c["required"] or c["id"] in requested):
        verdict = "incomplete"
    elif "warn" in st:
        verdict = "ready_with_warnings"
    else:
        verdict = "ready"
    return {
        "schemaVersion": "aibox.audio-diagnostics/v1",
        "scope": scope,
        "route": route,
        "verdict": verdict,
        "diagnosis": diagnosis,
        "checks": checks,
        "summary": {k: st.count(k) for k in ("pass", "warn", "fail", "skipped")},
        "optionalTests": optional,
    }


def probe_of(s, key):
    CALLS.append(key)
    return s.get("probes", {}).get(key)


def alsa_routes_to_pulse(text):
    """True where an uncommented pcm.!default block (or single line) selects the pulse plugin."""
    lines = [l for l in (text or "").splitlines() if not l.lstrip().startswith("#")]
    for n, line in enumerate(lines):
        m = re.match(r"\s*pcm\.!default\b(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest.startswith("{"):
            body, depth, k = [rest[1:]], 1 + rest.count("{") - 1 - rest.count("}"), n
            depth = 1 + rest[1:].count("{") - rest.count("}")
            while depth > 0 and k + 1 < len(lines):
                k += 1
                depth += lines[k].count("{") - lines[k].count("}")
                body.append(lines[k])
            return any(re.search(r"\btype\s+pulse\b", b) for b in body)
        return rest.strip('"') == "pulse"
    return False


def container_check(s):
    del CALLS[:]
    flags = s.get("flags", {})
    env = s.get("env", {})
    checks = []
    missing = [b for b in CONTAINER_BINARIES if b not in s.get("commands", [])]
    if not s.get("files", {}).get("alsaPlugin", False):
        missing.append("alsa-plugin")
    c1 = _check("client-binaries", "fail" if missing else "pass", True, detail={"missing": missing} if missing else None, cls="client_missing")
    checks.append(c1)
    server = env.get("PULSE_SERVER")
    route, _, _, _ = parse_server(server)
    if server is None:
        c2 = _check("bridge-env", "fail", True, cls="client_misconfigured")
    elif route == "unrecognized":
        c2 = _check("bridge-env", "warn", True)
    elif env.get("AUDIODRIVER") != "pulseaudio":
        c2 = _check("bridge-env", "warn", True, detail={"server": server})
    else:
        c2 = _check("bridge-env", "pass", True, detail={"server": server})
    checks.append(c2)
    if c1["status"] == "fail" or c2["status"] == "fail":
        c3 = _check("server-reachable", "skipped", True, reason="prerequisite_failed")
    else:
        p = probe_of(s, "pactl info")
        if p and p["exit"] == 0 and not p.get("timedOut"):
            c3 = _check("server-reachable", "pass", True, detail={"flavor": _flavor(p["stdout"])})
        else:
            c3 = _check("server-reachable", "fail", True, detail={"cause": classify_cause(p or {})}, cls="host_service_unreachable")
    checks.append(c3)
    sources = None
    if c3["status"] != "pass":
        c4 = _check("sink-present", "skipped", True, reason="prerequisite_failed")
    else:
        p = probe_of(s, "pactl list short sinks")
        if p["exit"] != 0 or p.get("timedOut"):
            c4 = _check("sink-present", "fail", True, detail={"cause": classify_cause(p)}, cls="host_service_unreachable")
        else:
            n = len([l for l in p["stdout"].splitlines() if l.strip()])
            c4 = _check("sink-present", "pass" if n else "fail", True, detail={"count": n}, cls="host_service_no_device")
    checks.append(c4)
    if c3["status"] != "pass":
        c5 = _check("source-present", "skipped", False, reason="prerequisite_failed")
    else:
        p = probe_of(s, "pactl list short sources")
        if p["exit"] != 0 or p.get("timedOut"):
            c5 = _check("source-present", "fail", False, detail={"cause": classify_cause(p)}, cls="host_service_unreachable")
        else:
            lines = [l.split("\t") for l in p["stdout"].splitlines() if l.strip()]
            sources = len([l for l in lines if len(l) > 1 and not l[1].endswith(".monitor")])
            c5 = _check("source-present", "pass" if sources else "warn", False, detail={"count": sources})
    checks.append(c5)
    checks.append(_check("alsa-route", "pass" if alsa_routes_to_pulse(s.get("files", {}).get("asoundConf")) else "warn", False))
    if not flags.get("play"):
        c7 = _check("output-play", "skipped", False, reason="not_requested")
    elif c3["status"] != "pass" or c4["status"] != "pass":
        c7 = _check("output-play", "skipped", False, reason="prerequisite_failed")
    else:
        p = probe_of(s, "play -q -n synth 0.5 sine 440")
        c7 = _check("output-play", "pass" if p["exit"] == 0 and not p.get("timedOut") else "fail", False, cls="output_failed")
    checks.append(c7)
    if not flags.get("inputTest"):
        c8 = _check("input-level", "skipped", False, reason="not_requested")
    elif c3["status"] != "pass" or c5["status"] != "pass" or not sources:
        c8 = _check("input-level", "skipped", False, reason="prerequisite_failed")
    elif probe_of(s, "pactl get-default-source")["stdout"].strip().endswith(".monitor"):
        c8 = _check("input-level", "skipped", False, reason="prerequisite_failed")
    else:
        p = probe_of(s, "parec")
        if p["exit"] != 0 or p.get("timedOut"):
            c8 = _check("input-level", "fail", False, detail={"cause": classify_cause(p)}, cls="input_failed")
        else:
            peak = p["samplePeak"]
            c8 = _check("input-level", "pass" if peak > 3 else "warn", False, detail={"peak": "signal" if peak > 3 else "silent", "seconds": flags.get("seconds", 2)})
    checks.append(c8)
    return _finish("container", route if route in ("tcp", "socket") else "unknown", checks,
                   {"play": bool(flags.get("play")), "inputTest": bool(flags.get("inputTest"))})


def parse_module(line):
    args = line.split("\t")[2] if line.count("\t") >= 2 else " ".join(line.split()[2:])
    return dict(t.split("=", 1) for t in args.split() if "=" in t)


def acl_class(kv):
    acl = [a for a in kv.get("auth-ip-acl", "").split(";") if a]
    if kv.get("auth-anonymous", "").lower() in TRUE_VALUES or "0.0.0.0/0" in acl or "::/0" in acl:
        return "open"
    if not acl:
        return "cookie_only"
    for a in acl:
        if "/" in a:
            prefix = int(a.split("/")[1])
            if prefix < (64 if ":" in a else 16):
                return "broad"
    return "scoped"


ACL_ORDER = ["scoped", "cookie_only", "broad", "open"]


def bind_class(addr):
    host = addr.rsplit(":", 1)[0].strip("[]")
    if host in ("*", "0.0.0.0", "::", ""):
        return "any"
    if host.startswith("127.") or host in ("::1", "localhost"):
        return "loopback"
    return "specific"


def host_check(s):
    del CALLS[:]
    flags = s.get("flags", {})
    port = flags.get("port", 4714)
    route = flags.get("route", "tcp")
    tcp = route == "tcp"
    ids = [("pactl-present", True), ("server-running", True), ("tcp-module" if tcp else "unix-socket", True),
           ("tcp-exposure", tcp), ("tcp-listening", tcp), ("persistence", False), ("autostart", False), ("loopback-connect", False)]
    if s.get("inContainer"):
        checks = [_check(i, "skipped", r, reason="not_authorized") for i, r in ids]
        d = _finish("host", route, checks, {"play": False, "inputTest": False})
        d["diagnosis"] = {"class": "host_scope_refused", "cause": None}
        return d
    checks = []
    c1 = _check("pactl-present", "pass" if "pactl" in s.get("commands", []) else "fail", True, cls="host_tools_missing")
    checks.append(c1)
    flavor = None
    darwin = s["platform"] == "darwin"
    if c1["status"] != "pass":
        c2 = _check("server-running", "skipped", True, reason="prerequisite_failed")
    elif darwin and tcp:
        if "pgrep" not in s.get("commands", []):
            c2 = _check("server-running", "skipped", True, reason="command_absent")
        else:
            p = probe_of(s, "pgrep -x pulseaudio")
            if p and p["exit"] == 0:
                flavor = "pulseaudio"
                c2 = _check("server-running", "pass", True, detail={"flavor": flavor})
            else:
                c2 = _check("server-running", "fail", True, cls="server_not_running")
    elif tcp and s.get("files", {}).get("xdgRuntimeDirSet", True) is False:
        c2 = _check("server-running", "skipped", True, reason="prerequisite_failed")
    elif tcp and s["platform"] == "linux" and s.get("files", {}).get("xdgSocket", True) is False:
        c2 = _check("server-running", "fail", True, cls="server_not_running")
    else:
        p = probe_of(s, "pactl info")
        if p and p["exit"] == 0 and not p.get("timedOut"):
            flavor = _flavor(p["stdout"])
            c2 = _check("server-running", "pass", True, detail={"flavor": flavor})
        else:
            c2 = _check("server-running", "fail", True, cls="server_not_running")
    checks.append(c2)
    modules = []
    bind = None
    if tcp:
        if c2["status"] != "pass":
            c3 = _check("tcp-module", "skipped", True, reason="prerequisite_failed")
        else:
            mp_ = probe_of(s, "pactl list short modules")
            if mp_["exit"] != 0 or mp_.get("timedOut"):
                cause = classify_cause(mp_)
                lines = []
                if cause in ("access_denied", "connection_terminated"):
                    c3 = _check("tcp-module", "fail", True, detail={"cause": cause}, cls="acl_refuses_loopback")
                else:
                    c3 = _check("tcp-module", "fail", True, detail={"cause": cause}, cls="tcp_module_missing")
                modules = []
            else:
                lines = [l for l in mp_["stdout"].splitlines() if "module-native-protocol-tcp" in l]
            modules = [parse_module(l) for l in lines]
            if mp_["exit"] != 0 or mp_.get("timedOut"):
                pass
            elif not modules:
                c3 = _check("tcp-module", "fail", True, cls="tcp_module_missing")
            else:
                chosen = next((m for m in modules if int(m.get("port", 4713)) == port), modules[0])
                mp = int(chosen.get("port", 4713))
                c3 = _check("tcp-module", "pass" if mp == port else "warn", True, detail={"port": mp})
        checks.append(c3)
        if not modules:
            c4 = _check("tcp-exposure", "skipped", True, reason="prerequisite_failed")
        else:
            cls = max((acl_class(m) for m in modules), key=ACL_ORDER.index)
            c4 = _check("tcp-exposure", {"scoped": "pass", "broad": "warn", "cookie_only": "warn", "open": "fail"}[cls], True, detail={"acl": cls}, cls="exposure_open")
        checks.append(c4)
        if not modules:
            c5 = _check("tcp-listening", "skipped", True, reason="prerequisite_failed")
        elif "ss" in s.get("commands", []) or "lsof" in s.get("commands", []):
            if "ss" in s.get("commands", []):
                out = probe_of(s, "ss -ltnH")["stdout"]
                addrs = [l.split()[3] for l in out.splitlines() if len(l.split()) >= 4 and l.split()[3].endswith(f":{port}")]
            else:
                out = probe_of(s, f"lsof -nP -iTCP:{port} -sTCP:LISTEN")["stdout"]
                addrs = [l.split()[-2] if l.rstrip().endswith("(LISTEN)") else l.split()[-1] for l in out.splitlines()[1:] if l.strip()]
            if not addrs:
                c5 = _check("tcp-listening", "fail", True, cls="port_not_listening")
            else:
                b = bind = bind_class(addrs[0])
                c5 = _check("tcp-listening", "warn" if b == "loopback" and s["platform"] != "darwin" else "pass", True, detail={"bind": b})
        else:
            c5 = _check("tcp-listening", "skipped", True, reason="command_absent")
        checks.append(c5)
    else:
        if c2["status"] != "pass":
            c3 = _check("unix-socket", "skipped", True, reason="prerequisite_failed")
        else:
            c3 = _check("unix-socket", "pass" if s.get("files", {}).get("xdgSocket") else "fail", True, cls="socket_missing")
        checks.append(c3)
        checks += [_check("tcp-exposure", "skipped", False, reason="not_applicable"), _check("tcp-listening", "skipped", False, reason="not_applicable")]
    if not tcp or flavor == "pipewire" or c2["status"] != "pass":
        checks.append(_check("persistence", "skipped", False, reason="not_applicable" if (not tcp or flavor == "pipewire") else "prerequisite_failed"))
    else:
        text = s.get("files", {}).get("userDefaultPa") or s.get("files", {}).get("systemDefaultPa") or s.get("files", {}).get("homebrewDefaultPa")
        lines = [l for l in (text or "").splitlines() if not l.lstrip().startswith("#") and "module-native-protocol-tcp" in l]
        checks.append(_check("persistence", "pass" if any(f"port={port}" in l for l in lines) else "warn", False))
    if s.get("platform") != "darwin":
        checks.append(_check("autostart", "skipped", False, reason="not_applicable"))
    else:
        out = probe_of(s, "launchctl list")
        checks.append(_check("autostart", "pass" if out and "pulseaudio" in out["stdout"].lower() else "warn", False))
    if not tcp:
        checks.append(_check("loopback-connect", "skipped", False, reason="not_applicable"))
    elif darwin:
        checks.append(_check("loopback-connect", "skipped", False, reason="not_applicable"))
    elif not modules:
        checks.append(_check("loopback-connect", "skipped", False, reason="prerequisite_failed"))
    elif bind == "specific":
        checks.append(_check("loopback-connect", "skipped", False, reason="not_applicable"))
    else:
        p = probe_of(s, f"pactl info@tcp:127.0.0.1:{port}")
        checks.append(_check("loopback-connect", "pass" if p and p["exit"] == 0 else "warn", False))
    return _finish("host", route, checks, {"play": False, "inputTest": False})
