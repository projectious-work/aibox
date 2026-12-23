"""Fake `devcontainer` and `docker` of the V1-21 suite.

Written from the `fakes` section of environment-lifecycle/v3/interfaces.json,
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


def load_json(path):
    """devcontainer.json and JSON-shaped Compose files of the cases."""
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return {}
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        return {}


def subst(value, root, wsf):
    if isinstance(value, str):
        value = value.replace("${localWorkspaceFolderBasename}", os.path.basename(root))
        value = value.replace("${localWorkspaceFolder}", root)
        value = value.replace("${containerWorkspaceFolderBasename}", os.path.basename(wsf))
        value = value.replace("${containerWorkspaceFolder}", wsf)
        return re.sub(r"\$\{localEnv:[^:}]+(?::([^}]*))?\}", lambda m: m.group(1) or "", value)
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


def workspace_of(f, opts, conf):
    root = opts.get("--workspace-folder", f.cfg["root"])
    if opts.get("--mount-workspace-git-root") != "false":
        wt = git_worktree(root)
        if wt:
            root = wt
    wsf = conf.get("workspaceFolder") or "/workspaces/" + os.path.basename(root)
    return root, wsf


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
        doc = load_json(paths[0])
        services = doc.get("services", {})
        for n, (name, svc) in enumerate(sorted(services.items(), key=lambda kv: kv[0] != conf.get("service"))):
            mounts = []
            for v in svc.get("volumes", []):
                if isinstance(v, str):
                    parts = v.split(":")
                    src, dst = parts[0], parts[1]
                    rw = not (len(parts) > 2 and "ro" in parts[2].split(","))
                    kind = "bind" if src.startswith((".", "/")) else "volume"
                else:
                    src, dst, kind, rw = v.get("source", ""), v.get("target"), v.get("type", "volume"), not v.get("read_only")
                if kind == "bind":
                    src = os.path.normpath(os.path.join(os.path.dirname(paths[0]), src))
                    mounts.append({"Type": "bind", "Name": "", "Source": src, "Destination": dst, "RW": rw})
                else:
                    mounts.append({"Type": "volume", "Name": src, "Source": "/var/lib/docker/volumes/%s/_data" % src,
                                   "Destination": dst, "RW": rw})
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
    mounted, wsf = workspace_of(f, opts, conf)
    if "stdout" in rc:
        return rc.get("exit", 0), rc["stdout"], ""
    merged = rc.get("mergedConfiguration")
    if merged is None:
        merged = {k: subst(conf[k], f.cfg["root"], wsf)
                  for k in ("mounts", "privileged", "capAdd", "securityOpt") if k in conf}
    out = {"mergedConfiguration": merged, "featuresConfiguration": {"featureSets": rc.get("featureSets", [])},
           "workspace": {"workspaceFolder": wsf, "workspaceMount": "type=bind,source=%s,target=%s" % (mounted, wsf)}}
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
        if rc.get("hang"):
            hang(f)
        with f:
            f.after_call(sub, args)
        return code, out, err
    b = behaviour(f, sub)
    if fault:
        b.update({k: fault[k] for k in ("stdout", "stderr", "exit") if k in fault})
        if fault["exit"] != 0 and not fault.get("applyEffect"):
            b["effect"] = "none"
    if b["delayMillis"]:
        time.sleep(b["delayMillis"] / 1000)
    opts = parse_args(args)
    out = b.get("stdout")
    with f:
        if b["effect"] == "build_image":
            im = f.cfg["buildResultImage"]
            if all(i["id"] != im["id"] for i in f.st["images"]):
                f.st["images"].append(dict(im))
        elif b["effect"] in ("create_container", "start_container"):
            cid = create_containers(f, opts)
            if out is None:
                out = json.dumps({"outcome": "success", "containerId": cid})
        f.after_call(sub, args)
    if b["hang"]:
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
