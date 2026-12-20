"""Reference model for harness-state@v2 (non-normative).

It implements the rules of docs/specs/harness-state/v2/interfaces.json (`selection`,
`state`, `mcp`, `hooks`) so that the golden fixtures are derived, not
hand-written. The Go implementation of V1-10 is checked against the same
fixtures. The rules, not this file, are the contract.
"""
import copy
import hashlib
import json
import os
import re
import tomllib

import credential_delivery_reference as ct

IDS = ["claude", "codex", "gemini", "aider", "continue", "cursor", "copilot", "opencode", "hermes", "tau", "vibe", "pi"]
HOST_ONLY = {"cursor"}
PINS = {"claude": "2.1.308", "codex": "0.165.0", "gemini": "0.66.0", "aider": "0.86.2", "continue": "1.5.47",
        "copilot": "1.0.105", "opencode": "1.19.5", "hermes": "0.19.0", "tau": "0.3.13", "vibe": "3.0.3", "pi": "1.8.0"}
STATE_DIRS = {"claude": [".claude", ".claude.json"], "codex": [".codex"], "gemini": [".gemini"], "aider": [".aider"],
              "continue": [".continue"], "cursor": [], "copilot": [".copilot"],
              "opencode": [".config/opencode", ".local/share/opencode", ".local/state/opencode"],
              "hermes": [".hermes"], "tau": [".tau"], "vibe": [".vibe"], "pi": [".pi"]}
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
FEATURE_RE = re.compile(r"^(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9._/-]+/)?aibox-features/ai/([a-z]+)(?:[:@].+)?$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
SENSITIVE_KINDS = ["broad_bind_mount", "runtime_socket_mount", "privileged", "host_namespace", "host_hook"]
FINDING_ORDER = ["launch_config_invalid", "harness_invalid_id", "harness_not_in_catalog", "launch_requested_not_installed",
                 "installed_not_launched", "order_entry_disabled", "host_only_no_pane", "version_unsupported",
                 "home_user_unknown", "home_not_persistent", "home_not_inspected", "home_read_only", "sensitive_request_present"]
SEVERITY = {c: ("warning" if c in {"launch_config_invalid", "harness_invalid_id", "harness_not_in_catalog",
                                   "launch_requested_not_installed", "version_unsupported", "home_not_persistent",
                                   "home_read_only", "sensitive_request_present"} else "info") for c in FINDING_ORDER}
TRUE_FLAGS = {"readonly", "ro", "readonly=true", "ro=true", "readonly=1", "ro=1"}


def _mounts(doc):
    out = []
    mounts = doc.get("mounts")
    for item in mounts if isinstance(mounts, list) else []:
        if isinstance(item, str):
            parts, flags = {}, set()
            for tok in item.split(","):
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    parts[{"src": "source", "dst": "target", "destination": "target"}.get(k, k)] = v
                flags.add(tok)
            out.append((parts.get("type"), parts.get("target", "").rstrip("/") or parts.get("target"), bool(flags & TRUE_FLAGS)))
        elif isinstance(item, dict):
            t = item.get("target")
            out.append((item.get("type"), t.rstrip("/") if isinstance(t, str) and len(t) > 1 else t, item.get("readOnly") is True or item.get("readonly") is True))
    return out


def home_of(doc):
    user = doc.get("remoteUser") if isinstance(doc.get("remoteUser"), str) and doc.get("remoteUser") else None
    if user is None and isinstance(doc.get("containerUser"), str) and doc.get("containerUser"):
        user = doc["containerUser"]
    if user is None or not USER_RE.match(user):
        return None, None
    return user, "/root" if user == "root" else "/home/" + user


def state(doc):
    """Return the harnessState object (static, `probed` false) for a parsed devcontainer.json."""
    features = doc.get("features") if isinstance(doc.get("features"), dict) else {}
    selected = {}
    bad_version = set()
    for key, opts in features.items():
        m = FEATURE_RE.match(key)
        if not m or m.group(1) not in PINS:
            continue
        hid = m.group(1)
        version = opts.get("version") if isinstance(opts, dict) else opts if isinstance(opts, str) else None
        if version is None or version == PINS[hid]:
            selected[hid] = PINS[hid]
        else:
            selected[hid] = None
            bad_version.add(hid)
    findings = []  # (code, harness)
    cust = doc.get("customizations") if isinstance(doc.get("customizations"), dict) else {}
    aibox = cust.get("aibox") if isinstance(cust.get("aibox"), dict) else {}
    section = aibox.get("harnesses")
    order, launch, invalid_cfg = [], {}, False
    if section is not None:
        ok = isinstance(section, dict) and set(section) <= {"order", "launch"}
        o = section.get("order", []) if ok else None
        l = section.get("launch", {}) if ok else None
        ok = ok and isinstance(o, list) and all(isinstance(x, str) for x in o) and len(set(o)) == len(o)
        ok = ok and isinstance(l, dict) and all(isinstance(v, dict) and set(v) <= {"enabled"} and isinstance(v.get("enabled", False), bool) for v in l.values())
        if ok:
            order, launch = o, l
        else:
            invalid_cfg = True
    if invalid_cfg:
        findings.append(("launch_config_invalid", None))
    named = []
    for hid in list(order) + list(launch):
        if not ID_RE.match(hid):
            findings.append(("harness_invalid_id", None))
        elif hid not in IDS:
            findings.append(("harness_not_in_catalog", None))
        elif hid not in named:
            named.append(hid)
    requested = {}
    for hid in named:
        explicit = launch.get(hid, {}).get("enabled")
        requested[hid] = explicit if explicit is not None else hid in order
    included = [h for h in IDS if h in selected or h in named]
    panes = [h for h in order if h in requested and requested[h] and h not in HOST_ONLY]
    panes += [h for h in IDS if h in requested and requested[h] and h not in HOST_ONLY and h not in panes]
    harnesses = []
    for hid in included:
        host = hid in HOST_ONLY
        sel = hid in selected
        req = requested.get(hid, False)
        explicit = launch.get(hid, {}).get("enabled")
        if host:
            status = "host_only"
            findings.append(("host_only_no_pane", hid))
        elif sel and req:
            status = "launchable"
        elif sel:
            status = "installed_not_launched"
            findings.append(("installed_not_launched", hid))
        elif req:
            status = "requested_not_installed"
            findings.append(("launch_requested_not_installed", hid))
        else:
            status = "not_requested"
        if hid in order and explicit is False:
            findings.append(("order_entry_disabled", hid))
        if hid in bad_version:
            findings.append(("version_unsupported", hid))
        harnesses.append({
            "id": hid, "kind": "host_only" if host else "container", "status": status,
            "feature": {"id": None if host else "ai/" + hid, "selected": sel, "selectedVersion": selected.get(hid)},
            "launch": {"enabled": explicit, "ordered": hid in order, "requested": req, "position": panes.index(hid) + 1 if hid in panes else None},
            "stateDirs": list(STATE_DIRS[hid]),
        })
    user, path = home_of(doc)
    kind, ro = "none", False
    if path is not None:
        for mtype, target, readonly in _mounts(doc):
            if target == path:
                kind = "named_volume" if mtype == "volume" else "bind" if mtype == "bind" else "other"
                ro = readonly
                break
        if kind == "none" and doc.get("dockerComposeFile") is not None:
            kind = "not_inspected"
    else:
        kind = "none"
    persistent = kind in ("named_volume", "bind", "other") and not ro
    if harnesses:
        if path is None:
            findings.append(("home_user_unknown", None))
        elif kind == "none":
            findings.append(("home_not_persistent", None))
        elif kind == "not_inspected":
            findings.append(("home_not_inspected", None))
        elif ro:
            findings.append(("home_read_only", None))
    delivery, _ = ct.classify(doc)
    kinds = sorted({e["kind"] for e in delivery if e["kind"] in SENSITIVE_KINDS})
    count = sum(1 for e in delivery if e["kind"] in SENSITIVE_KINDS)
    if count:
        findings.append(("sensitive_request_present", None))
    seen, ordered = set(), []
    for code, hid in sorted(findings, key=lambda f: (FINDING_ORDER.index(f[0]), IDS.index(f[1]) if f[1] else -1)):
        if (code, hid) not in seen:
            seen.add((code, hid))
            ordered.append({"code": code, "severity": SEVERITY[code], "harness": hid})
    return {
        "schemaVersion": "aibox.harness-state/v1", "probed": False, "harnesses": harnesses, "panes": panes,
        "home": {"user": user, "path": path, "mount": {"kind": kind, "readOnly": ro}, "persistent": persistent},
        "authority": {"sensitiveRequestCount": count, "kinds": kinds},
        "findings": ordered,
    }


# ---------------------------------------------------------------------------
# Merge (mcp and hooks). Project scope only.

MCP_TARGETS = {"claude": (".mcp.json", "json", "${%s}"), "cursor": (".cursor/mcp.json", "json", "${env:%s}"),
               "gemini": (".gemini/settings.json", "json", "$%s"), "codex": (".codex/config.toml", "toml", None),
               "continue": (".continue/mcpServers/{name}.json", "perfile", None),
               "pi": (".pi/mcp.json", "json", "${%s}")}
HOOK_TARGETS = {"claude": (".claude/settings.json", "groups", ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop", "SessionEnd"]),
                "codex": (".codex/hooks.json", "groups", ["SessionStart", "UserPromptSubmit", "PreToolUse"]),
                "gemini": (".gemini/settings.json", "groups", ["BeforeAgent", "AfterAgent", "Notification", "SessionEnd"]),
                "cursor": (".cursor/hooks.json", "flat", ["preToolUse", "beforeMCPExecution"])}
REFUSE_REASONS = ["native_file_unparseable", "native_shape_mismatch", "path_escape", "not_regular_file", "write_failed", "duplicate_marker"]


class Refuse(Exception):
    """The file (or the whole run, for path rules) is refused and nothing is written."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _no_dups(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate key")
        d[k] = v
    return d


def load_json(text):
    """Strict JSON: no comment, no trailing comma, no duplicate key, no NaN."""
    def bad(_):
        raise ValueError("non-finite number")
    try:
        return json.loads(text, object_pairs_hook=_no_dups, parse_constant=bad)
    except ValueError:
        raise Refuse("native_file_unparseable")


def check_project(project, home, passwd_home=None):
    """B6: the project directory must not be a home, an ancestor of one or inside one (symlinks resolved first).
    The homes are $HOME and the passwd home of the effective user; an unset or empty HOME refuses."""
    if not home:
        raise Refuse("path_escape")
    p = os.path.realpath(project)
    for hm in (home, passwd_home):
        if not hm:
            continue
        h = os.path.realpath(hm)
        if p == h or h.startswith(p.rstrip("/") + "/") or p.startswith(h.rstrip("/") + "/"):
            raise Refuse("path_escape")
    return p


def check_target(project, rel):
    """M4: the target stays inside the project; no component below the project is a symlink; a file is regular."""
    base = os.path.realpath(project)
    path = os.path.join(project, rel)
    real = os.path.realpath(path)
    if real != base and not real.startswith(base + "/"):
        raise Refuse("path_escape")
    cur = project
    for part in rel.split("/"):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise Refuse("not_regular_file")
    if os.path.lexists(path) and not os.path.isfile(path):
        raise Refuse("not_regular_file")
    return real


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def mcp_entry(harness, spec):
    """Native entry (without marker) or (None, reason)."""
    _, fmt, envfmt = MCP_TARGETS[harness]
    env = spec.get("envPassthrough") or []
    if spec["command"].rsplit("/", 1)[-1] == "aibox":
        return None, "operator_endpoint"
    if fmt == "json":
        entry = {"command": spec["command"], "args": list(spec.get("args", []))}
        if env:
            entry["env"] = {n: envfmt % n for n in env}
        return entry, None
    if fmt == "perfile":
        if env:
            return None, "env_reference_unsupported"
        return {"name": spec["name"], "command": spec["command"], "args": list(spec.get("args", []))}, None
    return {"command": spec["command"], "args": list(spec.get("args", [])), "env_vars": list(env)}, None


def toml_body(name, entry):
    lines = ["[mcp_servers.%s]" % name, "command = %s" % json.dumps(entry["command"], ensure_ascii=False),
             "args = [%s]" % ", ".join(json.dumps(a, ensure_ascii=False) for a in entry["args"])]
    if entry["env_vars"]:
        lines.append("env_vars = [%s]" % ", ".join(json.dumps(a) for a in entry["env_vars"]))
    return "\n".join(lines) + "\n"


FENCE = re.compile(r"^# aibox-managed:begin owner=(\S+) name=(\S+) sha256=([0-9a-f]{64})\n(.*?)^# aibox-managed:end\n", re.M | re.S)


def _toml(text):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise Refuse("native_file_unparseable")


def merge_toml(text, owner, wanted, results):
    """wanted: name -> (entry|None, reason). Byte-preserving outside fences.

    The whole file is parsed before (TOML 1.0) and after the merge; a collision is the parsed key
    mcp_servers.<name> whatever the syntax. A fence must hold exactly its own table, and that parsed table must
    equal the parsed table of the whole file, so keys or sub-tables added outside the fence refuse the file."""
    whole = _toml(text)
    fences = list(FENCE.finditer(text))
    if text.count("# aibox-managed:begin") != len(fences) or text.count("# aibox-managed:end") != len(fences):
        raise Refuse("native_shape_mismatch")
    servers = whole.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise Refuse("native_shape_mismatch")
    seen = set()
    for m in fences:
        key = (m.group(1), m.group(2))
        if key in seen:
            raise Refuse("duplicate_marker")
        seen.add(key)
        body = _toml(m.group(4))
        if set(body) != {"mcp_servers"} or set(body["mcp_servers"]) != {m.group(2)}:
            raise Refuse("native_shape_mismatch")
        if servers.get(m.group(2)) != body["mcp_servers"][m.group(2)]:
            raise Refuse("native_shape_mismatch")
    blocks = {m.group(2): m for m in fences if m.group(1) == owner}
    foreign = {m.group(2) for m in fences if m.group(1) != owner}
    unfenced = set(servers) - {m.group(2) for m in fences}
    out = text
    for name in sorted(set(blocks) | set(wanted)):
        entry, reason = wanted.get(name, (None, None))
        m = blocks.get(name)
        if name in wanted and entry is None:
            results.append((name, "skipped", reason)); continue
        if name in wanted:
            body = toml_body(name, entry)
            h = hashlib.sha256(body.encode()).hexdigest()
            block = "# aibox-managed:begin owner=%s name=%s sha256=%s\n%s# aibox-managed:end\n" % (owner, name, h, body)
            if m:
                if hashlib.sha256(m.group(4).encode()).hexdigest() != m.group(3):
                    results.append((name, "skipped", "user_edited")); continue
                if m.group(0) == block:
                    results.append((name, "unchanged", None)); continue
                out = out.replace(m.group(0), block); results.append((name, "updated", None)); continue
            if name in foreign:
                results.append((name, "skipped", "foreign_owner")); continue
            if name in unfenced:
                results.append((name, "skipped", "name_collision")); continue
            out = out + ("" if out == "" or out.endswith("\n\n") else ("\n" if out.endswith("\n") else "\n\n")) + block
            results.append((name, "added", None))
        else:
            if hashlib.sha256(m.group(4).encode()).hexdigest() != m.group(3):
                results.append((name, "skipped", "user_edited")); continue
            out = out.replace(m.group(0), ""); results.append((name, "removed", None))
    if out != text:
        _toml(out)  # the result must parse; otherwise nothing is written
    return out


def marker(owner, name, entry):
    return {"owner": owner, "name": name, "sha256": digest(entry)}


def strip_marker(entry):
    return {k: v for k, v in entry.items() if k != "_aibox_managed"}


def _marker_of(entry):
    mk = entry.get("_aibox_managed") if isinstance(entry, dict) else None
    return mk if isinstance(mk, dict) else None


def merge_json_map(container, owner, wanted, results, harness=None):
    """container: dict name -> entry (mcpServers). wanted: name -> (entry, reason).

    A marker counts only when its name equals the key of the entry; otherwise the entry is unmarked (the user's).
    For pi, names equal after '-' <-> '_' normalisation are the same server."""
    norm = (lambda n: n.replace("-", "_")) if harness == "pi" else (lambda n: n)
    def valid(name, cur):
        mk = _marker_of(cur)
        return mk if mk is not None and mk.get("name") == name else None
    mine_names = {n for n, e in container.items() if (valid(n, e) or {}).get("owner") == owner}
    for name in sorted(set(wanted) | mine_names):
        cur = container.get(name)
        entry, reason = wanted.get(name, (None, None))
        mk = valid(name, cur) if cur is not None else None
        mine = mk is not None and mk.get("owner") == owner
        if name in wanted and entry is None:
            results.append((name, "skipped", reason)); continue
        if name in wanted:
            new = dict(entry, _aibox_managed=marker(owner, name, entry))
            if cur is None:
                if any(k != name and norm(k) == norm(name) for k in container):
                    results.append((name, "skipped", "name_collision"))
                else:
                    container[name] = new; results.append((name, "added", None))
            elif mine:
                if digest(strip_marker(cur)) != mk.get("sha256"):
                    results.append((name, "skipped", "user_edited"))
                elif cur == new:
                    results.append((name, "unchanged", None))
                else:
                    container[name] = new; results.append((name, "updated", None))
            elif mk is not None:
                results.append((name, "skipped", "foreign_owner"))
            else:
                results.append((name, "skipped", "name_collision"))
        else:
            if digest(strip_marker(cur)) != mk.get("sha256"):
                results.append((name, "skipped", "user_edited"))
            else:
                del container[name]; results.append((name, "removed", None))


def dumps(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def merge_mcp(harness, existing_text, source):
    """Merge one source document into the native MCP file of `harness`. Returns (new_text, results).
    existing_text None means the file is absent. For `continue` use merge_perfile. Raises Refuse."""
    owner = source["owner"]
    wanted = {}
    for spec in source.get("mcpServers", []):
        if spec.get("harnesses") and harness not in spec["harnesses"]:
            continue
        wanted[spec["name"]] = mcp_entry(harness, spec)
    results = []
    fmt = MCP_TARGETS[harness][1]
    if fmt == "toml":
        text = merge_toml(existing_text or "", owner, wanted, results)
        results.sort(key=lambda r: r[0])
        return text, results
    doc = load_json(existing_text) if existing_text else {}
    if not isinstance(doc, dict) or not isinstance(doc.get("mcpServers", {}), dict):
        raise Refuse("native_shape_mismatch")
    servers = doc.setdefault("mcpServers", {})
    merge_json_map(servers, owner, wanted, results, harness)
    results.sort(key=lambda r: r[0])
    return dumps(doc), results


def merge_perfile(existing, source):
    """existing: stem -> file text for every file of the directory. Returns (stem -> new text | None (delete), results).
    A file counts as managed only when its marker name equals its file stem."""
    owner = source["owner"]
    out, results = {}, []
    wanted = {}
    for spec in source.get("mcpServers", []):
        if spec.get("harnesses") and "continue" not in spec["harnesses"]:
            continue
        wanted[spec["name"]] = spec
    for name, spec in sorted(wanted.items()):
        entry, reason = mcp_entry("continue", spec)
        cur = existing.get(name)
        if entry is None:
            results.append((name, "skipped", reason)); continue
        new = dict(entry, _aibox_managed=marker(owner, name, entry))
        if cur is None:
            out[name] = dumps(new); results.append((name, "added", None)); continue
        doc = load_json(cur)
        if not isinstance(doc, dict):
            raise Refuse("native_shape_mismatch")
        mk = _marker_of(doc)
        if mk is None or mk.get("name") != name:
            results.append((name, "skipped", "name_collision"))
        elif mk.get("owner") != owner:
            results.append((name, "skipped", "foreign_owner"))
        elif digest(strip_marker(doc)) != mk.get("sha256"):
            results.append((name, "skipped", "user_edited"))
        elif doc == new:
            results.append((name, "unchanged", None))
        else:
            out[name] = dumps(new); results.append((name, "updated", None))
    for name, text in sorted(existing.items()):
        if name in wanted:
            continue
        try:
            doc = load_json(text)
        except Refuse:
            continue
        mk = _marker_of(doc)
        if mk is None or mk.get("name") != name or mk.get("owner") != owner:
            continue
        if digest(strip_marker(doc)) != mk.get("sha256"):
            results.append((name, "skipped", "user_edited"))
        else:
            out[name] = None; results.append((name, "removed", None))
    results.sort(key=lambda r: r[0])
    return out, results


def hook_group(harness, spec):
    entry = {"hooks": [dict({"type": "command", "command": spec["command"]}, **({"timeout": spec["timeoutSeconds"]} if "timeoutSeconds" in spec else {}))]}
    if "matcher" in spec:
        entry = dict({"matcher": spec["matcher"]}, **entry)
    return entry


FLAT_SUFFIX = re.compile(r" # aibox-managed owner=(\S+) name=(\S+) sha256=([0-9a-f]{64})$")


def merge_hooks(harness, existing_text, source):
    owner = source["owner"]
    _, shape, events = HOOK_TARGETS[harness]
    doc = load_json(existing_text) if existing_text else ({"version": 1} if shape == "flat" else {})
    if not isinstance(doc, dict) or not isinstance(doc.get("hooks", {}), dict) or any(not isinstance(v, list) for v in doc.get("hooks", {}).values()):
        raise Refuse("native_shape_mismatch")
    hooks = doc.setdefault("hooks", {})
    results = []
    wanted = {}
    for spec in source.get("hooks", []):
        if spec.get("harnesses") and harness not in spec["harnesses"]:
            continue
        if spec["event"] not in events:
            results.append((spec["name"], "skipped", "unsupported_event")); continue
        wanted[spec["name"]] = spec

    def mk_of(item):
        if shape == "groups":
            mk = _marker_of(item)
            return dict(mk) if mk and set(mk) >= {"owner", "name"} else None
        m = FLAT_SUFFIX.search(item.get("command", "")) if isinstance(item, dict) else None
        return {"owner": m.group(1), "name": m.group(2), "sha256": m.group(3)} if m else None

    def plain(item):
        if shape == "groups":
            return strip_marker(item)
        return dict(item, command=FLAT_SUFFIX.sub("", item["command"]))

    def build(spec):
        if shape == "groups":
            g = hook_group(harness, spec)
            return dict(g, _aibox_managed=marker(owner, spec["name"], g))
        g = {"command": spec["command"]}
        return dict(g, command="%s # aibox-managed owner=%s name=%s sha256=%s" % (spec["command"], owner, spec["name"], digest(g)))

    # duplicate markers of this owner anywhere in the file refuse the whole file
    counts = {}
    for arr in hooks.values():
        for it in arr:
            mk = mk_of(it)
            if mk and mk["owner"] == owner:
                counts[mk["name"]] = counts.get(mk["name"], 0) + 1
    if any(c > 1 for c in counts.values()):
        raise Refuse("duplicate_marker")

    def locate(name):
        for ev, arr in hooks.items():
            for i, it in enumerate(arr):
                mk = mk_of(it)
                if mk and mk["owner"] == owner and mk["name"] == name:
                    return ev, i
        return None

    for name, spec in sorted(wanted.items()):
        new = build(spec)
        loc = locate(name)
        if loc is None:
            if any((mk_of(it) or {}).get("name") == name for arr in hooks.values() for it in arr):
                results.append((name, "skipped", "foreign_owner")); continue
            hooks.setdefault(spec["event"], []).append(new); results.append((name, "added", None)); continue
        ev, i = loc
        cur = hooks[ev][i]
        if digest(plain(cur)) != mk_of(cur)["sha256"]:
            results.append((name, "skipped", "user_edited"))
        elif ev != spec["event"]:
            del hooks[ev][i]
            if not hooks[ev]:
                del hooks[ev]
            hooks.setdefault(spec["event"], []).append(new); results.append((name, "updated", None))
        elif cur == new:
            results.append((name, "unchanged", None))
        else:
            hooks[ev][i] = new; results.append((name, "updated", None))
    for event, arr in list(hooks.items()):
        removed_here = False
        for it in list(arr):
            mk = mk_of(it)
            if mk and mk["owner"] == owner and mk["name"] not in wanted:
                if digest(plain(it)) != mk["sha256"]:
                    results.append((mk["name"], "skipped", "user_edited"))
                else:
                    arr.remove(it); removed_here = True; results.append((mk["name"], "removed", None))
        if removed_here and not arr:
            del hooks[event]
    results.sort(key=lambda r: r[0])
    return dumps(doc), results
