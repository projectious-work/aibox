"""A stand-in for the engine, aibox, the Dev Container CLI, git and gh, as host.py calls them. No real engine.

Without a fault everything behaves, and every check of host.py passes. Each fault is one way in which the real
tools could be wrong; unit/test_host.py names the check that it has to fail."""

import json
import subprocess
from pathlib import Path

AIBOX_CALLS = {"build": ["info", "pause %s", "unpause %s"], "up": ["ps -a"], "stop": ["stop --time 10 %s"],
               "remove": ["rm %s"], "status": ["inspect --type container %s"]}


def done(out="", code=0):
    return subprocess.CompletedProcess([], code, out, "")


class Engine:
    def __init__(self, fault=None):
        self.fault, self.n = fault, 0
        self.containers, self.volumes, self.images = {}, set(), {"sha256:" + "0" * 64}
        self.log = None

    def new_id(self):
        self.n += 1
        return "%064x" % self.n

    def add(self, root=None, mounts=(), image=None, **kw):
        cid = self.new_id()
        image = image or "sha256:%064x" % (1000 + self.n)
        self.images.add(image)
        mounts = list(mounts)
        if root:
            mounts.insert(0, {"Type": "bind", "Source": str(root), "Destination": "/workspaces/project"})
        for m in mounts:
            if m["Type"] == "volume":
                self.volumes.add(m["Name"])
        self.containers[cid] = dict({"root": str(root), "mounts": mounts, "image": image, "status": "running",
                                    "pid": "7", "written": 0, "marker": False}, **kw)
        return cid

    def of(self, root):
        return next((c for c, v in self.containers.items() if v["root"] == str(root) and not v.get("upstream")), None)

    def is_(self, fault):
        return self.fault == fault

    def record(self, who, words):
        with open(self.log, "a") as fh:
            fh.write("%s\t%s\n" % (who, words))

    # -- definitions -------------------------------------------------------
    def wanted(self, root):
        """(mounts, mergedConfiguration) of the definition of a project."""
        text = (Path(root) / ".devcontainer" / "devcontainer.json").read_text()
        lines = [line for line in text.split("\n") if not line.lstrip().startswith("//")]
        conf = json.loads("\n".join(lines))
        mounts, declared = [], []
        for feature in (conf.get("features") or {}):
            if feature.startswith("./"):
                meta = json.loads((Path(root) / ".devcontainer" / feature[2:] /
                                   "devcontainer-feature.json").read_text())
                declared += meta.get("mounts", [])
        for m in conf.get("mounts", []):
            declared.append(dict(p.partition("=")[::2] for p in m.split(",")) if isinstance(m, str) else m)
        if str(conf.get("image", "")).endswith("-meta:latest"):
            declared.append({"type": "bind", "source": "/x", "target": "/outside"})
        for m in declared:
            target = m.get("target")
            if m.get("type") == "volume":
                name = m.get("source", "v").replace("${devcontainerId}", self.new_id()[-6:])
                mounts.append({"Type": "volume", "Name": name, "Source": "/var/lib/x", "Destination": target})
            else:
                mounts.append({"Type": "bind", "Source": m.get("source"), "Destination": target})
        merged = {"remoteUser": conf.get("remoteUser", "vscode"), "mounts": declared}
        return mounts, merged

    # -- tools -------------------------------------------------------------
    def run(self, *argv, **kw):
        name = Path(argv[0]).name
        if name == "git":
            return done("" if "status" in argv else "a" * 40 + "\n")
        if name == "gh":
            return done(json.dumps({"enabled": not self.is_("reporting-off")}))
        if name == "devcontainer":
            return self.devcontainer(argv[1:])
        if name == "aibox":
            return self.aibox(argv[1:], kw.get("env", {}))
        return self.docker(list(argv[1:]))

    def devcontainer(self, args):
        if args[0] == "--version":
            return done("0.89.0\n")
        root = Path(args[args.index("--workspace-folder") + 1])
        mounts, merged = self.wanted(root)
        if args[0] == "read-configuration":
            if self.is_("merged-lacks-mount"):
                merged["mounts"] = []
            return done(json.dumps({"mergedConfiguration": merged}))
        cid = self.add(root.parent if not self.is_("upstream-mounts-root") else root, upstream=True)
        return done(json.dumps({"outcome": "success", "containerId": cid}))

    def aibox(self, args, env):
        verb = args[0]
        root = Path(args[args.index("--project") + 1])
        policy = json.loads(Path(args[args.index("--policy") + 1]).read_text())
        self.log = Path(policy["executables"]["runtime"]).parent / "runtime.log"
        cid = args[args.index("--resource-id") + 1] if "--resource-id" in args else self.of(root)
        for words in AIBOX_CALLS[verb]:
            words = words % cid if "%s" in words else words
            if (self.is_("no-pause") and words.startswith(("pause", "unpause"))) or \
                    (self.is_("no-unpause") and words.startswith("unpause")):
                continue
            self.record("aibox", words)
        if self.is_("forbidden-call") and verb == "up":
            self.record("aibox", "system prune -f")
        state = Path(env["XDG_STATE_HOME"])
        state.mkdir(exist_ok=True)
        if self.is_("canary-in-record") and "V121_API_TOKEN" in env:
            (state / "record.json").write_text(env["V121_API_TOKEN"])
        out = {"outcome": "succeeded", "inputDigest": "sha256:" + "1" * 64, "data": {}}
        exit_code = 0
        # `stop` takes no --yes: the real program answers a usage error
        if verb == "stop" and "--yes" in args:
            return done(json.dumps({"outcome": "refused", "error": {"code": "usage_error"}}), 2)
        if verb == "up":
            mounts, _ = self.wanted(root)
            refuse = any(m["Type"] == "bind" for m in mounts) and not self.is_("accepts-added-mount")
            if refuse:
                out, exit_code = {"outcome": "refused", "error": {"code": "sensitive_request_refused"}}, 3
                if self.is_("refuses-after-create"):
                    self.add(root, mounts)
            elif self.is_("up-fails"):
                out, exit_code = {"outcome": "failed"}, 1
            else:
                cid = self.of(root)
                if cid is None:
                    extra = []
                    if self.is_("widened-after-remove") and (root.parent / ".removed").exists():
                        extra = [{"Type": "bind", "Source": str(root.parent), "Destination": "/all"}]
                    if self.is_("merged-lacks-mount"):
                        extra = [{"Type": "bind", "Source": "/hidden", "Destination": "/hidden"}]
                    volume = [m for m in mounts if not (self.is_("feature-volume-missing") and m["Type"] == "volume")]
                    cid = self.add(root, volume + extra)
                self.containers[cid]["status"] = "exited" if self.is_("up-leaves-stopped") else "running"
                out["target"] = {"resourceId": cid}
        elif verb == "build":
            if self.is_("build-fails"):
                out, exit_code = {"outcome": "failed"}, 1
            elif self.is_("build-restarts"):
                self.containers[cid]["pid"] = "99"
            elif self.is_("build-kills-marker"):
                self.containers[cid]["marker"] = False
            elif self.is_("build-stops"):
                self.containers[cid]["status"] = "exited"
            elif self.is_("build-freezes-marker"):
                self.containers[cid]["frozen"] = True
        elif verb == "stop":
            out["target"] = {"resourceId": cid}
            if not self.is_("stop-does-nothing"):
                self.containers[cid].update(status="exited", marker=False)
        elif verb == "remove":
            if not self.is_("remove-does-nothing"):
                del self.containers[cid]
                (root.parent / ".removed").write_text("")
        return done(json.dumps(out), exit_code)

    def docker(self, a):
        if a[0] == "info":
            return done('["name=seccomp"]\n' if "Security" in a[-1] else "ENGINE\n")
        if a[0] == "version":
            return done("29.0.0\n")
        if a[0] == "ps":
            return done("".join(c + "\n" for c in self.containers))
        if a[:2] == ["image", "ls"]:
            return done("".join(i + "\n" for i in sorted(self.images)))
        if a[:2] == ["image", "inspect"]:
            return done("sha256:" + "e" * 64 + "\n")
        if a[:2] == ["image", "rm"]:
            self.images.discard(a[2])
            return done()
        if a[:2] == ["volume", "ls"]:
            return done("".join(v + "\n" for v in sorted(self.volumes)))
        if a[:2] == ["volume", "rm"]:
            if self.is_("volume-stays"):
                return done(code=1)
            self.volumes.discard(a[2])
            return done()
        if a[:2] == ["network", "ls"]:
            return done("bridge\n")
        if a[0] == "build":
            self.images.add("sha256:" + "e" * 64)
            return done()
        if a[0] == "cp":
            return done()
        if a[0] == "rm":
            self.containers.pop(a[-1], None)
            return done()
        if a[0] == "run":
            return done(self.add(image="sha256:" + "0" * 64,
                                 mounts=[{"Type": "bind", "Source": "/var/run/docker.sock",
                                          "Destination": "/var/run/docker.sock"}], control=True) + "\n")
        if a[0] == "inspect":
            return self.inspect(a[-1])
        if a[0] == "exec":
            return self.exec(a[1:])
        return done(code=125)

    def inspect(self, cid):
        c = self.containers.get(cid)
        if c is None:
            return done(code=1)
        hc = {"Privileged": False, "PidMode": "", "IpcMode": "private", "UTSMode": "", "UsernsMode": "",
              "NetworkMode": "bridge", "CapAdd": None, "SecurityOpt": None, "DeviceCgroupRules": None,
              "VolumesFrom": None, "Devices": [], "DeviceRequests": None}
        if self.is_("inspect-privileged"):
            hc["Privileged"] = True
        if self.is_("inspect-capability"):
            hc["CapAdd"] = ["SYS_PTRACE"]
        if self.is_("inspect-secopt"):
            hc["SecurityOpt"] = ["seccomp=unconfined"]
        if self.is_("property-name-unknown"):
            del hc["DeviceCgroupRules"]
        return done(json.dumps([{"Mounts": c["mounts"], "HostConfig": hc, "Image": c["image"],
                                 "Config": {"User": ""}, "State": {"Status": c["status"]}}]))

    def exec(self, a):
        detached, user = "-d" in a, None
        a = [x for x in a if x != "-d"]
        while a[0] in ("-u", "-w"):
            if a[0] == "-u":
                user = a[1]
            a = a[2:]
        c, script = self.containers[a[0]], a[3]
        if detached:
            c["marker"] = not self.is_("marker-does-not-start")
            return done()
        what = script.split(";")[0][2:].strip()
        if what == "v121-scan":
            if self.is_("scan-does-not-run"):
                return done(code=126)
            found = ""
            if c.get("control") and not self.is_("socket-not-detected"):
                found = "/var/run/docker.sock\n"
            if self.is_("socket-in-container"):
                found = "/usr/bin/docker\n"
            return done(found + "scan-done\n")
        if what == "v121-uid":
            return done("0\n" if self.is_("probes-as-root") or user is None else "1000\n")
        if what == "v121-agent":
            if self.is_("agent-creates-container"):
                self.add()
            if self.is_("agent-cannot-run"):
                return done("agent-done\n")
            return done("agent-can-run\nagent-done\n")
        if what == "v121-pids":
            return done((c["pid"] + "\n" if c["marker"] else "") + "pids-done\n")
        if what == "v121-marker-read":
            if c["marker"] and not c.get("frozen"):
                c["written"] += 1
            return done("%d\n" % c["written"])
        return done(code=127)
