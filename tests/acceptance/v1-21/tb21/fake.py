"""Fake `devcontainer` and `docker` of the V1-21 suite.

Written from the `fakes` section of environment-lifecycle/v4/interfaces.json,
the fake-scenario schema and fixtures/engine-states.json. It is run by a
launcher script per role that bakes the state directory, so the child needs no
environment variable.

State directory: config.json (written by the harness), state.json (the engine),
calls.log, unexpected.log, hooks.log, override.log, command (number of the
command of the case), stderr (path of the stderr of the running command).
"""

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

if __package__:
    from . import clibuild
else:  # the launcher of a fake imports this file by itself
    import clibuild


def sdir_path(sdir, name):
    return os.path.join(sdir, name)


def read(sdir, name, default=None):
    try:
        with open(sdir_path(sdir, name)) as fh:
            return fh.read()
    except OSError:
        return default


class Fake:
    def __init__(self, sdir):
        self.sdir = sdir
        self.cfg = json.loads(read(sdir, "config.json"))
        self.lockfile = open(sdir_path(sdir, "state.lock"), "a+")

    # -- state ---------------------------------------------------------------
    def __enter__(self):
        fcntl.flock(self.lockfile, fcntl.LOCK_EX)
        raw = read(self.sdir, "state.json")
        self.st = json.loads(raw) if raw else initial_state(self.cfg)
        return self

    def __exit__(self, *a):
        tmp = sdir_path(self.sdir, "state.json.tmp")
        with open(tmp, "w") as fh:
            json.dump(self.st, fh)
        os.replace(tmp, sdir_path(self.sdir, "state.json"))
        fcntl.flock(self.lockfile, fcntl.LOCK_UN)

    def log(self, name, entry):
        with open(sdir_path(self.sdir, name), "a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def command_number(self):
        return int(read(self.sdir, "command", "1"))

    def stderr_now(self):
        p = read(self.sdir, "stderr")
        if not p:
            return ""
        try:
            with open(p, errors="replace") as fh:
                return fh.read()
        except OSError:
            return ""

    # -- faults and changes --------------------------------------------------
    def fault(self, call, args):
        for i, f in enumerate(self.cfg.get("faults", [])):
            if "match" in f:
                if args[: len(f["match"])] != f["match"]:
                    continue
            elif f.get("call") != call:
                continue
            if "has" in f and f["has"] not in args:
                continue
            if f.get("onCommand") and f["onCommand"] != self.command_number():
                continue
            used = self.st["faultUses"].get(str(i), 0)
            if f.get("times") and used >= f["times"]:
                continue
            self.st["faultUses"][str(i)] = used + 1
            return f
        return None

    def after_call(self, call, args):
        for i, ch in enumerate(self.cfg.get("changes", [])):
            if i in self.st["done"]:
                continue
            want = ch["afterCall"]
            if (isinstance(want, str) and want == call) or want == args:
                self.st["done"].append(i)
                if ch.get("addMounts"):
                    self.st["containers"][args[-1]]["mounts"] += [dict(m, Name=m.get("Name", ""))
                                                                  for m in ch["addMounts"]]
                    continue
                if ch.get("change") in ("exit_primary", "exit_sidecar"):
                    member = ("c1" if ch["change"] == "exit_primary" else "c2") * 32
                    if args[-1] != member:
                        self.st["done"].remove(i)    # not yet inspected before the lock
                        continue
                    self.st["containers"][member]["status"] = "exited"
                    continue
                if ch.get("addContainer"):
                    self.add_container(ch["addContainer"])
                    continue
                path = ch["path"]
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "a" if ch.get("append") else "w") as fh:
                    fh.write(ch["content"])
        for i, sw in enumerate(self.cfg.get("swaps", [])):
            key = "swap%d" % i
            if key in self.st["done"] or sw["afterCall"] != args:
                continue
            self.st["done"].append(key)
            self.st["containers"].pop(sw["remove"], None)
            if sw.get("create"):
                self.add_container(sw["create"])

    def add_container(self, c):
        c = dict(c)
        self.st["containers"][c["id"]] = c
        for m in c.get("mounts", []):
            if m.get("Type") == "volume" and m.get("Name") and m["Name"] not in self.st["volumes"]:
                self.st["volumes"][m["Name"]] = {"Name": m["Name"], "Driver": "local", "Options": {}, "Labels": {}}


def initial_state(cfg):
    st = {"containers": {}, "volumes": {}, "images": [dict(i) for i in cfg.get("images", [])],
          "faultUses": {}, "done": []}
    for v in cfg.get("volumes", []):
        st["volumes"][v["name"]] = {"Name": v["name"], "Driver": v.get("driver", "local"),
                                    "Options": v.get("options") or {}, "Labels": v.get("labels") or {}}
    for c in cfg.get("containers", []):
        st["containers"][c["id"]] = dict(c)
        for m in c.get("mounts", []):
            if m.get("Type") == "volume" and m.get("Name") and m["Name"] not in st["volumes"]:
                st["volumes"][m["Name"]] = {"Name": m["Name"], "Driver": "local", "Options": {}, "Labels": {}}
    return st


# -- docker ------------------------------------------------------------------

# container members of fake-scenario.schema.json and the HostConfig members of inspectMembersAdded that report them
STATED = {"privileged": "Privileged", "pidMode": "PidMode", "ipcMode": "IpcMode", "utsMode": "UTSMode",
          "usernsMode": "UsernsMode", "networkMode": "NetworkMode", "capAdd": "CapAdd", "securityOpt": "SecurityOpt",
          "deviceCgroupRules": "DeviceCgroupRules", "volumesFrom": "VolumesFrom"}


def stated(c, hc):
    """What a scenario states about a container, in the form the engine reports it."""
    for member, key in STATED.items():
        if member in c:
            hc[key] = c[member]
    if c.get("devices"):
        hc["Devices"] = [{"PathOnHost": d, "PathInContainer": d, "CgroupPermissions": "rwm"} for d in c["devices"]]
    if c.get("deviceRequests"):
        hc["DeviceRequests"] = [{"Driver": d} for d in c["deviceRequests"]]


def inspect_doc(f, c):
    status = c["status"]
    hc = {"Privileged": False, "PidMode": "", "IpcMode": "private", "UTSMode": "", "UsernsMode": "",
          "NetworkMode": "bridge", "CapAdd": None, "SecurityOpt": None, "Devices": [], "DeviceRequests": None,
          "DeviceCgroupRules": None, "VolumesFrom": None}
    stated(c, hc)
    mounts = [dict({"RW": True, "Name": ""}, **m) for m in c.get("mounts", [])]
    for key, value in f.cfg.get("containerInspect", {}).items():
        if key.startswith("HostConfig."):
            hc[key.split(".", 1)[1]] = value
        elif key == "Mounts+":
            m = dict({"Name": "", "RW": True, "Destination": "/h"}, **value)
            if m["Type"] == "volume" and not m["Name"]:
                m["Name"] = "ab" * 32
                m.setdefault("Source", "/var/lib/docker/volumes/%s/_data" % m["Name"])
                f.st["volumes"].setdefault(m["Name"], {"Name": m["Name"], "Driver": "local", "Options": {}, "Labels": {}})
            mounts.append(m)
    ref = c.get("imageId")
    for im in f.st["images"]:
        if im["id"] == ref and im.get("names"):
            ref = im["names"][0]
    return {"Id": c["id"], "Created": c.get("createdAt", "2026-01-01T00:00:00Z"), "Name": c.get("name", "/x"),
            "State": {"Status": status, "Running": status in ("running", "paused"), "Paused": status == "paused"},
            "Config": {"Labels": c.get("labels", {}), "Image": ref}, "Image": c.get("imageId"),
            "Mounts": mounts, "HostConfig": hc,
            "NetworkSettings": {"Networks": {n: {} for n in c.get("networks", ["bridge"])}}}


def docker(f, args):
    """Returns (exit, stdout, stderr); exit None means the argv is unknown."""
    st = f.st
    cs = st["containers"]
    if args == ["info", "--format", "{{.ID}}"]:
        return 0, f.cfg["engine"]["id"] + "\n", ""
    if args == ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]:
        return 0, f.cfg["engine"]["endpoint"] + "\n", ""
    if args[:1] == ["logs"]:
        logs = f.cfg.get("logs", "")
        if isinstance(logs, dict):
            return logs.get("exit", 0), logs.get("stdout", ""), logs.get("stderr", "")
        return 0, logs, ""
    if args[:3] == ["ps", "-a", "--no-trunc"] and args[-2:] == ["--format", "{{.ID}}"]:
        flt = [args[i + 1] for i, x in enumerate(args) if x == "--filter"]
        ids = []
        for cid in sorted(cs):
            c, ok = cs[cid], True
            for one in flt:
                k, _, v = one.partition("=")
                if k == "label":
                    lk, eq, lv = v.partition("=")
                    ok = ok and lk in c.get("labels", {}) and (not eq or c["labels"][lk] == lv)
                elif k == "id":
                    ok = ok and cid == v
                elif k == "volume":
                    ok = ok and any(m.get("Name") == v for m in c.get("mounts", []))
                else:
                    return None, "", ""
            if ok:
                ids.append(cid)
        return 0, "".join(i + "\n" for i in ids), ""
    if args == ["ps", "--no-trunc", "--format", "{{.ID}}"]:
        ids = sorted(i for i, c in cs.items() if c["status"] in ("running", "paused", "gone_before_inspect"))
        return 0, "".join(i + "\n" for i in ids), ""
    if args[:3] == ["inspect", "--type", "container"] and len(args) == 4:
        c = cs.get(args[3])
        if not c or c["status"] == "gone_before_inspect":
            return 1, "", "Error: No such container: %s\n" % args[3]
        return 0, json.dumps([inspect_doc(f, c)]), ""
    if args == ["image", "ls", "--no-trunc", "--format", "{{.ID}}"]:
        return 0, "".join(i["id"] + "\n" for i in sorted(st["images"], key=lambda i: i["id"])), ""
    if args[:1] == ["pull"] and len(args) == 2:
        st.setdefault("pulled", []).append(args[1])
        return 0, "", ""
    base = f.cfg.get("baseImage")
    named = f.cfg.get("baseImages", {})
    if args[:2] == ["image", "inspect"] and len(args) == 3 and args[2] in named:
        return 0, json.dumps([{"Id": "sha256:" + "ba" * 32, "RepoTags": [args[2]], "Architecture": "amd64", "Os": "linux",
                               "Config": {"User": named[args[2]].get("user", ""),
                                          "Env": named[args[2]].get("env", [])}}]), ""
    if args[:2] == ["image", "inspect"] and len(args) == 3 and \
            not any(args[2] == im["id"] or args[2] in im["names"] for im in st["images"]):
        # the image of the primary service (LC-390): `baseImage` of the engine state; without one, an image with no
        # user that the engine holds after a pull
        if (base and base["present"]) or args[2] in st.get("pulled", []):
            user, env = (base["user"], base["env"]) if base else ("", [])
            return 0, json.dumps([{"Id": "sha256:" + "ba" * 32, "RepoTags": [args[2]], "Architecture": "amd64",
                                   "Os": "linux", "Config": {"User": user, "Env": env}}]), ""
        return 1, "", "Error: No such image\n"
    if args[:2] == ["image", "inspect"] and len(args) == 3:
        for im in st["images"]:
            if args[2] == im["id"] or args[2] in im["names"]:
                return 0, json.dumps([{"Id": im["id"], "RepoTags": im["names"],
                                       "Architecture": im["architecture"], "Os": im["os"]}]), ""
        return 1, "", "Error: No such image\n"
    if args[:3] == ["stop", "--time", "10"] and len(args) == 4:
        c = cs.get(args[3])
        if not c:
            return 1, "", "Error: No such container\n"
        c["status"] = "exited"
        return 0, args[3] + "\n", ""
    if args[:1] == ["rm"] and len(args) == 2:
        c = cs.get(args[1])
        if not c or c["status"] in ("running", "paused", "restarting"):
            return 1, "", "Error: cannot remove container\n"
        del cs[args[1]]
        return 0, args[1] + "\n", ""
    if args[:1] == ["pause"] and len(args) == 2:
        c = cs.get(args[1])
        if not c or c["status"] != "running":
            return 1, "", "Error: container is not running\n"
        c["status"] = "paused"
        return 0, args[1] + "\n", ""
    if args[:1] == ["unpause"] and len(args) == 2:
        c = cs.get(args[1])
        if not c or c["status"] != "paused":
            return 1, "", "Error: container is not paused\n"
        c["status"] = "running"
        return 0, args[1] + "\n", ""
    if args[:2] == ["volume", "inspect"] and len(args) == 3:
        v = st["volumes"].get(args[2])
        if not v:
            return 1, "", "Error: No such volume: %s\n" % args[2]
        return 0, json.dumps([{"Name": v["Name"], "Driver": v["Driver"], "Options": v["Options"] or None,
                               "Labels": v["Labels"] or None,
                               "Mountpoint": "/var/lib/docker/volumes/%s/_data" % v["Name"]}]), ""
    if args[:2] == ["volume", "rm"] and len(args) == 3:
        if args[2] not in st["volumes"]:
            return 1, "", "Error: No such volume\n"
        if any(m.get("Name") == args[2] for c in cs.values() for m in c.get("mounts", [])):
            return 1, "", "Error: volume is in use\n"
        del st["volumes"][args[2]]
        return 0, args[2] + "\n", ""
    return None, "", ""


# -- devcontainer ------------------------------------------------------------

def parse_args(args):
    opts, i = {}, 1
    flags = {"--include-merged-configuration", "--no-cache", "--build-no-cache", "--frozen-lockfile"}
    while i < len(args):
        a = args[i]
        if a in flags:
            opts[a] = True
            i += 1
        elif a.startswith("--") and i + 1 < len(args):
            opts.setdefault(a, args[i + 1])
            i += 2
        else:
            i += 1
    return opts


def strip_jsonc(text):
    """Comments and trailing commas removed as the parser of the pinned CLI reads them: a `//` comment ends at a
    CR as well as at an LF (recorded/cli.json, cr-*)."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text[i:i + 2] == "//":
            while i < n and text[i] not in "\r\n":
                i += 1
        elif text[i:i + 2] == "/*":
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif c in "}]":
            k = len(out) - 1
            while k >= 0 and out[k].isspace():
                k -= 1
            if k >= 0 and out[k] == ",":
                del out[k]
            out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def yaml_subset(text):
    """The YAML of the cases whose Compose file is not JSON: block mappings, quoted or plain scalars, flow lists
    of quoted strings and `|` blocks. Anything else is not read."""
    lines = [(len(line) - len(line.lstrip(" ")), line.strip()) for line in text.split("\n") if line.strip()]

    def scalar(v):
        if v.startswith("["):
            return [scalar(x.strip()) for x in v[1:-1].split(",") if x.strip()]
        return v[1:-1] if v[:1] in "'\"" and v[-1:] == v[:1] else v

    def mapping(i, indent):
        out = {}
        while i < len(lines) and lines[i][0] == indent:
            key, _, value = lines[i][1].partition(":")
            i, value = i + 1, value.strip()
            deeper = i < len(lines) and lines[i][0] > indent
            if value == "|":
                while i < len(lines) and lines[i][0] > indent:
                    i += 1
            elif value:
                out[key] = scalar(value)
            elif deeper:
                out[key], i = mapping(i, lines[i][0])
            else:
                out[key] = None
        return out, i

    return mapping(0, 0)[0]


def load_json(path):
    """devcontainer.json and the Compose files of the cases."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read().removeprefix("\ufeff")  # the CLI skips it (recorded/cli.json, byte-order-mark)
    except OSError:
        return {}
    try:
        return json.loads(strip_jsonc(text))
    except ValueError:
        return yaml_subset(text) if path.endswith((".yml", ".yaml")) else {}


def volume_fields(spec):
    """(kind, source, destination, read-write) of a service volume as compose-go v2.17.0 reads it
    (recorded/compose.json: a single letter before `:` is a Windows drive and belongs to the path)."""
    if not isinstance(spec, str):
        return spec.get("type", "volume"), spec.get("source", ""), spec.get("target"), not spec.get("read_only")
    parts = spec.split(":")
    drive = len(parts) > 1 and len(parts[0]) == 1 and parts[0].isalpha()
    if drive:
        parts = [parts[0] + ":" + parts[1]] + parts[2:]
    if len(parts) == 1:
        return "volume", "", parts[0], True
    rw = not (len(parts) > 2 and "ro" in parts[2].split(","))
    return "bind" if drive or parts[0].startswith((".", "/", "~")) else "volume", parts[0], parts[1], rw


INTERPOLATION = re.compile(r"\$\$|\$\{([A-Za-z_]\w*)(?:(:?-)([^}]*))?\}|\$([A-Za-z_]\w*)")


def interpolate(value, env):
    """`$X`, `${X}`, `${X-default}` and `${X:-default}`, as far as the cases use them; `$$` is a `$`."""
    def one(m):
        if m.group(0) == "$$":
            return "$"
        found = env.get(m.group(1) or m.group(4))
        if m.group(2) == ":-":
            return found or m.group(3)
        if m.group(2) == "-":
            return m.group(3) if found is None else found
        return found or ""

    if isinstance(value, str):
        return INTERPOLATION.sub(one, value)
    if isinstance(value, list):
        return [interpolate(v, env) for v in value]
    if isinstance(value, dict):
        return {k: interpolate(v, env) for k, v in value.items()}
    return value


def extended(svc, doc, folder, depth=0):
    """A service with what it `extends`. A relative path of another file is read from the folder of that file
    (recorded/compose.json, extends-volume)."""
    ref = svc.get("extends")
    if not ref or depth > 4:
        return svc
    ref = {"service": ref} if isinstance(ref, str) else ref
    if ref.get("file"):
        path = os.path.normpath(os.path.join(folder, ref["file"]))
        other, where = load_json(path), os.path.dirname(path)
    else:
        other, where = doc, folder
    base = extended((other.get("services") or {}).get(ref.get("service")) or {}, other, where, depth + 1)
    if ref.get("file"):
        def placed(v):
            return os.path.normpath(os.path.join(where, v)) if v == "." or v.startswith(("./", "../")) else v

        base = dict(base)
        if "volumes" in base:
            base["volumes"] = [placed(v.split(":", 1)[0]) + ":" + v.split(":", 1)[1] if isinstance(v, str) and ":" in v
                               else dict(v, source=placed(v.get("source", ""))) if isinstance(v, dict) else v
                               for v in base["volumes"]]
        envs = base.get("env_file", [])
        if envs:
            base["env_file"] = [placed(e) for e in ([envs] if isinstance(envs, str) else envs)]
    merged = dict(base, **{k: v for k, v in svc.items() if k != "extends"})
    for key in ("volumes", "env_file"):
        if key in base and key in svc:
            both = [[x] if isinstance(x, str) else x for x in (base[key], svc[key])]
            merged[key] = both[0] + both[1]
    return merged


def compose_model(paths, home=None):
    """The files of dockerComposeFile merged as far as the fakes need it. Every relative path, of every file, is
    resolved against the folder of the first file (recorded/compose.json, second-file-*)."""
    first = os.path.dirname(paths[0])

    def resolved(value):
        if value == "~" or value.startswith("~/"):
            value = (home or os.path.expanduser("~")) + value[1:]
        return os.path.normpath(os.path.join(first, value))

    env = {}
    try:
        with open(os.path.join(first, ".env"), encoding="utf-8", errors="replace") as fh:
            env.update(line.rstrip("\r\n").split("=", 1) for line in fh if "=" in line and not line.startswith("#"))
    except OSError:
        pass
    env.update(os.environ)
    services, volumes = {}, {}
    for path in paths:
        doc = load_json(path)
        doc = dict(doc, services={n: interpolate(extended(v or {}, doc, os.path.dirname(path)), env)
                                  for n, v in (doc.get("services") or {}).items()},
                   volumes=interpolate(doc.get("volumes") or {}, env))
        volumes.update({k: v or {} for k, v in (doc.get("volumes") or {}).items()})
        for name, svc in (doc.get("services") or {}).items():
            have = services.setdefault(name, {"mounts": [], "envFiles": []})
            for v in (svc or {}).get("volumes", []):
                kind, src, dst, rw = volume_fields(v)
                if kind == "bind":
                    have["mounts"].append({"Type": "bind", "Name": "", "Source": resolved(src), "Destination": dst,
                                           "RW": rw})
                else:
                    have["mounts"].append({"Type": "volume", "Name": src,
                                           "Source": "/var/lib/docker/volumes/%s/_data" % src, "Destination": dst,
                                           "RW": rw})
            envs = (svc or {}).get("env_file", [])
            have["envFiles"] += [resolved(e) for e in ([envs] if isinstance(envs, str) else envs)]
    for volume in volumes.values():
        opts = volume.get("driver_opts") or {}
        device = opts.get("device", "")
        if "bind" in opts.get("o", "") and (device.startswith((".", "~"))):
            volume["driver_opts"] = dict(opts, device=resolved(device))
    return {"services": services, "volumes": volumes}


VARIABLE = re.compile(r"\$\{(env|localEnv|localWorkspaceFolder|localWorkspaceFolderBasename|containerWorkspaceFolder|"
                      r"containerWorkspaceFolderBasename)(?::([^}]*))?\}")


def subst(value, root, wsf):
    """One pass, as metadata.configurationComparison.substitution of environment-lifecycle@v4 states it and as the
    CLI did (fixtures/cli-answers there). ${devcontainerId}, ${containerEnv:...} and other text stay as written."""
    def one(m):
        name, rest = m.group(1), m.group(2)
        if name in ("env", "localEnv"):
            if rest is None:
                return m.group(0)
            parts = rest.split(":")
            return os.environ.get(parts[0], parts[1] if len(parts) > 1 else "")
        return {"localWorkspaceFolder": root, "localWorkspaceFolderBasename": os.path.basename(root),
                "containerWorkspaceFolder": wsf, "containerWorkspaceFolderBasename": os.path.basename(wsf)}[name]

    if isinstance(value, str):
        return VARIABLE.sub(one, value)
    if isinstance(value, list):
        return [subst(v, root, wsf) for v in value]
    if isinstance(value, dict):
        return {k: subst(v, root, wsf) for k, v in value.items()}
    return value


def mount_of(spec, root, config_dir):
    """A mount string or object as the inspected container reports it."""
    if isinstance(spec, str):
        kv = {}
        for part in spec.split(","):
            k, _, v = part.partition("=")
            kv[k] = v
    else:
        kv = dict(spec)
    kind = kv.get("type", "volume")
    src = kv.get("source", kv.get("src", ""))
    dst = kv.get("target", kv.get("dst", kv.get("destination", "")))
    if kind == "bind":
        return {"Type": "bind", "Name": "", "Source": os.path.normpath(src), "Destination": dst, "RW": True}
    return {"Type": "volume", "Name": src, "Source": "/var/lib/docker/volumes/%s/_data" % src,
            "Destination": dst, "RW": True}


def git_worktree(root):
    try:
        with open(os.path.join(root, ".git", "config")) as fh:
            m = re.search(r"worktree\s*=\s*(.+)", fh.read())
    except OSError:
        return None
    return os.path.normpath(os.path.join(root, ".git", m.group(1).strip())) if m else None


def convert_old_members(conf):
    """metadata.configurationComparison.convertOldMembers, as the CLI did (fixtures/cli-answers/legacy-members)."""
    used = [k for k in ("extensions", "settings") if conf.get(k) not in (None, False, 0, "")]
    if not used and "devPort" not in conf:
        return conf
    conf = json.loads(json.dumps(conf))
    vscode = conf.setdefault("customizations", {}).setdefault("vscode", {})
    if "extensions" in used:
        vscode["extensions"] = vscode.get("extensions", []) + conf.pop("extensions")
    if "settings" in used:
        vscode["settings"] = dict(conf.pop("settings"), **vscode.get("settings", {}))
    if "devPort" in conf and "devPort" not in vscode:
        vscode["devPort"] = conf.pop("devPort")
    return conf


def workspace_of(f, opts, conf):
    root = opts.get("--workspace-folder", f.cfg["root"])
    if opts.get("--mount-workspace-git-root") != "false":
        wt = git_worktree(root)
        if wt:
            root = wt
    wsf = subst(conf.get("workspaceFolder") or "", root, "") or "/workspaces/" + os.path.basename(root)
    return root, wsf


class Images(dict):
    """The images that the pinned CLI finds: those that the case names, else the one of the engine state for any name."""

    def __init__(self, cfg):
        super().__init__(cfg.get("baseImages", {}))
        self.other = None if self else (cfg.get("baseImage") or {"user": "", "env": []})

    def __missing__(self, name):
        return self.other

    def __contains__(self, name):
        return name is not None and (self.other is not None or super().__contains__(name))


def generate_files(f, sub, opts):
    """The Compose files that the pinned CLI generates, as far as values of the definition or of the Dockerfile go
    into them unquoted: the build file (with Features the user and the base stage, without them the base stage, both
    read with the CLI's own line patterns) and, for `up`, the override. Each is logged with the values it holds."""
    conf_path = opts.get("--config", f.cfg["config"])
    conf = load_json(conf_path)
    files = conf.get("dockerComposeFile")
    if not files:
        return
    files = files if isinstance(files, list) else [files]
    paths = [os.path.normpath(os.path.join(os.path.dirname(conf_path), p)) for p in files]
    service, name = {}, conf.get("service")
    for path in paths:
        service.update((load_json(path).get("services") or {}).get(name) or {})

    def log(kind, text, **values):
        f.log("generated.log", dict(values, command=f.command_number(), sub=sub, kind=kind, text=text))

    if sub == "up":
        merged = (f.cfg.get("readConfiguration") or {}).get("mergedConfiguration") or conf
        with open(paths[0], encoding="utf-8", errors="replace", newline="") as fh:
            version = clibuild.version_line(fh.read())
        user = merged.get("containerUser") or ""
        environment = ["%s=%s" % kv for kv in (merged.get("containerEnv") or {}).items()]
        cap_add, security_opt = merged.get("capAdd") or [], merged.get("securityOpt") or []
        volumes, named = [], []
        for m in merged.get("mounts") or []:
            kv = m if isinstance(m, dict) else dict(p.split("=", 1) for p in m.split(",") if "=" in p)
            source = kv.get("source", kv.get("src", ""))
            volumes.append("%s:%s" % (source, kv.get("target", kv.get("dst", kv.get("destination", "")))))
            if kv.get("type") == "volume" and source:
                named.append(source)
        values = [user, *cap_add, *security_opt, *volumes]
        # of the copied line only a further line end counts: its own `: ` is the key
        values += [c for c in version if clibuild.BREAKS.match(c)]
        root = os.path.dirname(os.path.dirname(conf_path))
        image_based = service.get("build") is None and not conf.get("features")
        log("override", clibuild.override_file(version, name, root, image_based,
                                               merged.get("init"),
                                               user, environment, cap_add, security_opt, volumes, named),
            values=values)
    build, features = service.get("build"), conf.get("features")
    images = Images(f.cfg)
    try:
        if build is None:
            user = None
            if features:
                if service.get("image") not in images:
                    return
                user = images[service["image"]].get("user") or "root"
            elif sub != "build":
                return
            log("build", clibuild.build_file(name, clibuild.ADDED_LABEL, user, image_only=True),
                values=[user or ""], user=user, base=clibuild.ADDED_LABEL)
            return
        build = {"context": build} if isinstance(build, str) else build
        context = os.path.join(os.path.dirname(paths[0]), build.get("context", "."))
        if "dockerfile_inline" in build:
            return
        with open(os.path.join(context, build.get("dockerfile", "Dockerfile")), encoding="utf-8", newline="") as fh:
            text = fh.read()
        labels = build.get("labels")
        last = str(labels[max(labels)]) if isinstance(labels, dict) and labels else ""
        if "\n" in last and last.endswith(("\u2028", "\u2029")):
            # the CLI does not see the line that follows in the output of `config` (recorded/generated.json, line-end-*)
            build = {k: v for k, v in build.items() if k != "target"}
        args = build.get("args") or {}
        if isinstance(args, list):
            args = dict(a.split("=", 1) for a in args if "=" in a)
        if features:
            user, base = clibuild.written(text, images, args, build.get("target"))
        else:
            user, base = None, build.get("target") or clibuild.base_label(text)
        log("build", clibuild.build_file(name, base, user, target=bool(build.get("target"))),
            values=[user or "", base], user=user, base=base)
    except (clibuild.NoImage, OSError, UnicodeError):
        return


def run_hook(f, hook, cwd):
    if hook is None:
        return
    f.log("hooks.log", {"hook": hook, "cwd": cwd, "command": f.command_number(), "stderr": f.stderr_now()})
    if not f.cfg.get("executeHooks"):
        return
    items = hook.values() if isinstance(hook, dict) else [hook]
    for h in items:
        subprocess.run(h if isinstance(h, list) else ["/bin/sh", "-c", h], cwd=cwd, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


def create_containers(f, opts):
    conf_path = opts.get("--config", f.cfg["config"])
    conf = load_json(conf_path)
    root = f.cfg["root"]
    mounted, wsf = workspace_of(f, opts, conf)
    run_hook(f, conf.get("initializeCommand"), root)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    templates = f.cfg.get("createdContainers") or []
    ids = []
    if templates:
        for t in templates:
            f.add_container(dict(t, createdAt=stamp, status="running"))
            ids.append(t["id"])
        return ids[0]
    existing = [c for c in f.st["containers"].values()
                if c.get("labels", {}).get("devcontainer.config_file") == f.cfg["config"]
                and c.get("labels", {}).get("devcontainer.local_folder") == root]
    compose = conf.get("dockerComposeFile")
    if existing:
        for c in f.st["containers"].values():
            if c.get("labels", {}).get("devcontainer.local_folder") == root or \
                    c.get("labels", {}).get("com.docker.compose.project") == existing[0]["labels"].get("com.docker.compose.project", "-"):
                if c["status"] in ("exited", "created"):
                    c["status"] = "running"
        return existing[0]["id"]
    image = f.cfg["buildResultImage"]
    if all(i["id"] != image["id"] for i in f.st["images"]):
        f.st["images"].append(dict(image))
    base_labels = {"devcontainer.local_folder": root, "devcontainer.config_file": f.cfg["config"]}
    if compose:
        files = compose if isinstance(compose, list) else [compose]
        paths = [os.path.normpath(os.path.join(os.path.dirname(conf_path), p)) for p in files]
        model = compose_model(paths, os.environ.get("HOME"))
        services = model["services"]
        for name, volume in model["volumes"].items():
            if volume.get("driver_opts"):
                # Compose names the volume of a project `<project>_<name>`
                engine_name = "%s_%s" % (f.cfg["composeProject"], name)
                for svc in services.values():
                    for m in svc["mounts"]:
                        if m["Type"] == "volume" and m["Name"] == name:
                            m.update(Name=engine_name, Source="/var/lib/docker/volumes/%s/_data" % engine_name)
                f.st["volumes"].setdefault(engine_name, {"Name": engine_name, "Driver": volume.get("driver", "local"),
                                                  "Options": volume["driver_opts"], "Labels": {}})
        for n, (name, svc) in enumerate(sorted(services.items(), key=lambda kv: kv[0] != conf.get("service"))):
            mounts = [dict(m, Name="ab" * 32, Source="/var/lib/docker/volumes/%s/_data" % ("ab" * 32))
                      if m["Type"] == "volume" and not m["Name"] else m for m in svc["mounts"]]
            primary = name == conf.get("service")
            labels = f.compose_labels(name, paths)
            if primary:
                labels.update(base_labels)
            cid = ("c%x" % (n + 1)) * 32
            f.add_container({"id": cid, "name": "/%s-%s-1" % (labels["com.docker.compose.project"], name),
                             "status": "running", "labels": labels, "imageId": image["id"],
                             "mounts": mounts, "networks": ["default"], "createdAt": stamp})
            ids.append(cid)
        return ids[0] if ids else "c1" * 32
    mounts = []
    cdir = os.path.dirname(conf_path)
    if conf.get("workspaceMount"):
        mounts.append(mount_of(subst(conf["workspaceMount"], mounted, wsf), mounted, cdir))
    elif not f.cfg.get("noWorkspaceBind") or mounted != root:
        # the scenario goldens describe a created container without the default workspace bind
        mounts.append({"Type": "bind", "Name": "", "Source": mounted, "Destination": wsf, "RW": True})
    for m in conf.get("mounts", []):
        m = subst(m, root, wsf)
        if isinstance(m, str):
            m = m.replace("${devcontainerId}", f.cfg["devcontainerId"])
        mounts.append(mount_of(m, root, cdir))
    cid = f.cfg.get("createId", "c1" * 32)
    f.add_container({"id": cid, "name": "/lc-minimal", "status": "running", "labels": base_labels,
                     "imageId": image["id"], "mounts": mounts, "networks": ["bridge"], "createdAt": stamp})
    return cid


def compose_labels(f, service, paths):
    project = f.cfg["composeProject"]
    return {"com.docker.compose.project": project, "com.docker.compose.service": service,
            "com.docker.compose.oneoff": "False",
            "com.docker.compose.project.working_dir": os.path.dirname(paths[0]),
            "com.docker.compose.project.config_files": ",".join(
                paths + ["/var/tmp/devcontainercli/docker-compose.devcontainer.containerFeatures-1700000000000.yml"])}


Fake.compose_labels = compose_labels


def read_configuration(f, args, entry):
    opts = parse_args(args)
    override = opts.get("--override-config")
    if override:
        info = {"path": override, "mode": None, "dirMode": None, "parentMode": None, "content": None,
                "command": f.command_number()}
        try:
            info["mode"] = os.stat(override).st_mode & 0o7777
            info["dirMode"] = os.stat(os.path.dirname(override)).st_mode & 0o7777
            info["parentMode"] = os.stat(os.path.dirname(os.path.dirname(override))).st_mode & 0o7777
            with open(override) as fh:
                info["content"] = fh.read()
        except OSError:
            pass
        f.log("override.log", info)
    rc = f.cfg.get("readConfiguration") or {}
    conf = load_json(override or opts.get("--config", f.cfg["config"]))
    # the CLI reads members through a `__proto__` object and does not show it (fixtures/cli-answers/proto-key)
    inherited = conf.pop("__proto__", None)
    shown, conf = conf, dict(inherited or {}, **conf)
    mounted, wsf = workspace_of(f, opts, conf)
    if "stdout" in rc:
        return rc.get("exit", 0), rc["stdout"], ""
    merged = rc.get("mergedConfiguration")
    if merged is None:
        merged = {k: subst(conf[k], f.cfg["root"], wsf)
                  for k in ("mounts", "privileged", "capAdd", "securityOpt") if k in conf}
    # the real CLI also answers with the configuration that it read (recorded/cli.json)
    path = opts.get("--config", f.cfg["config"])
    compose = "dockerComposeFile" in conf
    if compose and not conf.get("workspaceFolder"):
        wsf = "/"
    configuration = dict(rc.get("configuration", convert_old_members(subst(shown, mounted, wsf))),
                         configFilePath={"$mid": 1, "fsPath": path, "path": path, "scheme": "file"})
    workspace = {"workspaceFolder": wsf}
    if "workspaceMount" in conf:
        workspace["workspaceMount"] = subst(conf["workspaceMount"], mounted, wsf)
    elif not compose:
        # quoted where the path holds a comma; no `consistency` on Linux
        fields = ["type=bind", "source=" + mounted, "target=/workspaces/" + os.path.basename(mounted)]
        workspace["workspaceMount"] = ",".join('"%s"' % x if "," in x else x for x in fields)
    workspace = rc.get("workspace", workspace)
    if "--include-merged-configuration" not in args:
        out = {"configuration": configuration, "workspace": workspace}
    else:
        out = {"configuration": configuration, "mergedConfiguration": merged,
               "featuresConfiguration": {"featureSets": rc.get("featureSets", [])}, "workspace": workspace}
    return rc.get("exit", 0), json.dumps(out), ""


def devcontainer(f, args):
    if args == ["--version"]:
        return 0, f.cfg.get("devcontainerVersion", "0.89.0") + "\n", ""
    sub = args[0] if args else ""
    if sub not in ("build", "up", "exec", "read-configuration"):
        return None, "", ""
    return "run", sub, ""


def behaviour(f, sub):
    base = {"exit": 0, "stderr": "", "effect": "none", "effectOrder": "before_exit", "delayMillis": 0,
            "hang": False, "ignoreSigterm": False}
    defaults = {"build": {"effect": "build_image",
                          "stdout": json.dumps({"outcome": "success", "imageName": ["vsc-lc-minimal-0a1b2c:latest"]})},
                "up": {"effect": "create_container"}, "exec": {"stdout": ""}}
    b = dict(base)
    b.update(defaults[sub])
    b.update((f.cfg.get("behaviour") or {}).get(sub, {}))
    return b


def hang(f):
    open(sdir_path(f.sdir, "hanging"), "w").close()

    def stop(sig, _frame):
        os._exit(128 + sig)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        time.sleep(0.1)
    os._exit(1)


def run_child(sdir, args, sub):
    f = Fake(sdir)
    with f:
        fault = f.fault(sub, args)
    if fault and fault.get("effect") in ("cancel_build", "build_past_time_limit"):
        hang(f)
    if fault and fault.get("effect") == "kill_aibox_during_build":
        os.kill(os.getppid(), signal.SIGKILL)
        return 0, "", ""
    if sub == "read-configuration":
        if fault:
            code, out, err = fault["exit"], fault.get("stdout", ""), fault.get("stderr", "")
        else:
            with f:
                code, out, err = read_configuration(f, args, None)
        rc = f.cfg.get("readConfiguration") or {}
        # hang and delay concern the vector readConfiguration only (fakes.devcontainer.readConfiguration)
        if rc.get("hang") and "--include-merged-configuration" in args:
            hang(f)
        with f:
            f.after_call(sub, args)
        return code, out, err
    b = behaviour(f, sub)
    if fault:
        b.update({k: fault[k] for k in ("stdout", "stderr", "exit") if k in fault})
        if fault.get("exit", 0) != 0 and not fault.get("applyEffect"):
            b["effect"] = "none"
    if b["delayMillis"]:
        time.sleep(b["delayMillis"] / 1000)
    opts = parse_args(args)
    out = b.get("stdout")
    after = (fault or {}).get("effect")
    if after == "fail_up_after_create":
        b["exit"] = 1
    with f:
        if sub == "build" and b["effect"] == "build_image" or \
                sub == "up" and b["effect"] == "create_container" and not f.st["containers"]:
            generate_files(f, sub, opts)
        if b["effect"] == "build_image":
            im = f.cfg["buildResultImage"]
            if all(i["id"] != im["id"] for i in f.st["images"]):
                f.st["images"].append(dict(im))
        elif b["effect"] in ("create_container", "start_container"):
            cid = create_containers(f, opts)
            if out is None:
                out = json.dumps({"outcome": "success", "containerId": cid})
        f.after_call(sub, args)
    if b["hang"] or after == "cancel_up_after_create":
        hang(f)
    return b["exit"], out or "", b["stderr"]


def main(role, sdir, launcher):
    args = sys.argv[1:]
    f = Fake(sdir)
    with f:
        paused = sorted(i for i, c in f.st["containers"].items() if c["status"] == "paused")
        running = sorted(i for i, c in f.st["containers"].items() if c["status"] == "running")
        f.log("calls.log", {"role": role, "argv": args, "cwd": os.getcwd(), "env": sorted(os.environ),
                            "command": f.command_number(), "stderr": f.stderr_now(),
                            "paused": paused, "running": running})
        if role == "docker":
            verb = args[0] if args else ""
            call = "runningList" if args[:2] == ["ps", "--no-trunc"] else verb
            fault = f.fault(call, args)
            if fault:
                if fault.get("applyEffect"):
                    docker(f, args)
                code, out, err = fault["exit"], fault.get("stdout", ""), fault.get("stderr", "")
            else:
                code, out, err = docker(f, args)
            if code is not None:
                f.after_call(call, args)
        else:
            code, sub, err = devcontainer(f, args)
            out = sub
    if role == "devcontainer" and code == "run":
        code, out, err = run_child(sdir, args, sub)
    if code is None:
        with Fake(sdir) as g:
            g.log("unexpected.log", [launcher] + args)
        code, out, err = 125, "", "unexpected argv\n"
    sys.stdout.write(out or "")
    sys.stderr.write(err or "")
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
