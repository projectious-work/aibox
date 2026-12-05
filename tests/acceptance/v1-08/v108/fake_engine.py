"""Fake `devcontainer` and runtime (`docker`) executables of the offline journeys.

Written from the `fakes` protocol of interfaces.json and the scenario schema.
A launcher script per role bakes the state directory, so the child needs no
environment variable (a launcher with `-I` also ignores PYTHON* variables).

State directory files: scenario.json (resolved scenario plus optional `extra`
members of the harness), state.json (the engine), calls.log (one JSON object
per call), unexpected.log, signals.log, state.lock.
"""

from __future__ import annotations

import fcntl
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone

HOME_MOUNT = "/home/aibox"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Engine:
    def __init__(self, sdir: str):
        self.sdir = sdir
        self.sc = json.load(open(os.path.join(sdir, "scenario.json")))
        self.extra = self.sc.get("extra", {})
        self.lock = open(os.path.join(sdir, "state.lock"), "a+")

    def path(self, name: str) -> str:
        return os.path.join(self.sdir, name)

    # -- state ---------------------------------------------------------------
    def load(self) -> dict:
        p = self.path("state.json")
        if not os.path.exists(p):
            sc = self.sc
            st = {"containers": {c["id"]: dict(c) for c in sc["containers"] if not c.get("_seed")},
                  "images": [dict(i) for i in sc["images"]],
                  "volumes": {v["name"]: dict(v) for v in sc.get("volumes", [])},
                  "counts": {}, "done": []}
            for c in st["containers"].values():
                self._ensure_volumes(st, c)
            return st
        return json.load(open(p))

    def save(self, st: dict) -> None:
        tmp = self.path("state.json.tmp")
        json.dump(st, open(tmp, "w"))
        os.replace(tmp, self.path("state.json"))

    @staticmethod
    def _ensure_volumes(st: dict, c: dict) -> None:
        for m in c["mounts"]:
            if m["Type"] == "volume" and m["Name"] and m["Name"] not in st["volumes"]:
                st["volumes"][m["Name"]] = {"name": m["Name"], "driver": "local", "options": {},
                                            "labels": {}}

    def log(self, name: str, entry) -> None:
        with open(self.path(name), "a") as fh:
            fh.write(json.dumps(entry) + "\n")

    # -- docker --------------------------------------------------------------
    def docker(self, launcher: str, args: list[str]) -> int:
        with self.lock_ctx():
            st = self.load()
            code = self._docker(st, launcher, args)
            self.save(st)
        return code

    def lock_ctx(self):
        eng = self

        class Ctx:
            def __enter__(self_):
                fcntl.flock(eng.lock, fcntl.LOCK_EX)

            def __exit__(self_, *a):
                fcntl.flock(eng.lock, fcntl.LOCK_UN)
        return Ctx()

    def _count(self, st: dict, key: str) -> int:
        st["counts"][key] = st["counts"].get(key, 0) + 1
        return st["counts"][key]

    def _crash(self, st: dict, args: list[str], when: str) -> None:
        c = self.extra.get("crash")
        if not c or c["when"] != when or args[: len(c["match"])] != c["match"]:
            return
        if self._count(st, f"crash:{when}:{' '.join(c['match'])}") == c.get("occurrence", 1):
            self.save(st)
            os.kill(os.getppid(), signal.SIGKILL)
            os._exit(137)       # T19: never save again; the harness may edit the state once aibox is dead

    def _out(self, text: str) -> None:
        sys.stdout.write(text)

    def _docker(self, st: dict, launcher: str, args: list[str]) -> int:
        self._crash(st, args, "before")
        for fi, f in enumerate(self.sc["docker"]["faults"]):
            if args[: len(f["match"])] == f["match"]:
                if self._count(st, f"fault{fi}") <= f.get("skip", 0):
                    continue
                if f.get("vanish"):
                    st["containers"].pop(f["vanish"], None)
                if f.get("applyEffect", f["exit"] == 0):
                    self._effect(st, args)
                sys.stdout.write(f.get("stdout", ""))
                sys.stderr.write(f.get("stderr", ""))
                self._swaps(st, args)
                return f["exit"]
        code = self._effect(st, args)
        if code is None:
            self.log("unexpected.log", [launcher] + args)
            sys.stderr.write("unexpected argv\n")
            return 125
        self._crash(st, args, "after_effect")
        self._swaps(st, args)
        ae = self.extra.get("afterEffect")
        if ae and args[: len(ae["match"])] == ae["match"]:
            os.chmod(ae["chmod"][0], int(ae["chmod"][1], 8))
        self._delayed_kill(args)
        return code

    def _delayed_kill(self, args: list[str]) -> None:
        c = self.extra.get("crash")
        if c and c["when"] == "after_response" and args[: len(c["match"])] == c["match"]:
            ppid = os.getppid()
            if os.fork() == 0:
                os.setsid()
                time.sleep(c.get("delayMs", 30) / 1000)
                try:
                    if os.getppid() == ppid or True:
                        os.kill(ppid, signal.SIGKILL)
                finally:
                    os._exit(0)

    def _swaps(self, st: dict, args: list[str]) -> None:
        for i, sw in enumerate(self.sc["docker"]["swaps"]):
            if sw["afterCall"] == args and f"swap{i}" not in st["done"]:
                if self._count(st, f"swap-seen{i}") == sw.get("occurrence", 1):
                    st["done"].append(f"swap{i}")
                    st["containers"].pop(sw["remove"], None)
                    if sw.get("create"):
                        st["containers"][sw["create"]["id"]] = dict(sw["create"])
                        self._ensure_volumes(st, sw["create"])

    def _image_ref(self, st: dict, image_id: str) -> str:
        for im in st["images"]:
            if im["id"] == image_id and im["names"]:
                return im["names"][0]
        return image_id

    def _inspect(self, st: dict, c: dict) -> dict:
        return {"Id": c["id"], "Created": c["createdAt"], "Name": c["name"],
                "State": {"Status": c["status"], "Running": c["status"] == "running"},
                "Config": {"Labels": c["labels"], "Image": self._image_ref(st, c["imageId"])},
                "Image": c["imageId"], "Mounts": c["mounts"],
                "NetworkSettings": {"Networks": {n: {} for n in c["networks"]}}}

    def _effect(self, st: dict, a: list[str]) -> int | None:
        sc = self.sc
        cs = st["containers"]
        if a == ["info", "--format", "{{.ID}}"]:
            self._out(self.extra.get("engineId", sc["engine"]["id"]) + "\n")
            return 0
        if a == ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]:
            self._out(self.extra.get("endpoint", sc["engine"]["endpoint"]) + "\n")
            return 0
        if a[:3] == ["ps", "-a", "--no-trunc"] and a[-2:-1] == ["--format"] and a[-1] == "{{.ID}}":
            flt = [a[i + 1] for i, x in enumerate(a) if x == "--filter"]
            ids = []
            for cid in sorted(cs):
                c, ok = cs[cid], True
                for f in flt:
                    k, _, v = f.partition("=")
                    if k == "label":
                        lk, eq, lv = v.partition("=")
                        ok &= lk in c["labels"] and (not eq or c["labels"][lk] == lv)
                    elif k == "id":
                        ok &= cid == v
                    elif k == "volume":
                        ok &= any(m["Name"] == v or m["Source"] == v for m in c["mounts"])
                    else:
                        return None
                if ok:
                    ids.append(cid)
            self._out("".join(i + "\n" for i in ids))
            return 0
        if a[:3] == ["inspect", "--type", "container"] and len(a) == 4:
            c = cs.get(a[3])
            if not c:
                sys.stderr.write(f"Error: No such container: {a[3]}\n")
                return 1
            self._out(json.dumps([self._inspect(st, c)]))
            return 0
        if a == ["image", "ls", "--no-trunc", "--format", "{{.ID}}"]:
            self._out("".join(i["id"] + "\n" for i in sorted(st["images"], key=lambda i: i["id"])))
            return 0
        if a[:2] == ["image", "inspect"] and len(a) == 3:
            for im in st["images"]:
                if a[2] == im["id"] or a[2] in im["names"]:
                    self._out(json.dumps([{"Id": im["id"], "RepoTags": im["names"],
                                           "Architecture": im["architecture"], "Os": im["os"]}]))
                    return 0
            sys.stderr.write("Error: No such image\n")
            return 1
        if a[:3] == ["stop", "--time", "10"] and len(a) == 4:
            c = cs.get(a[3])
            if not c:
                sys.stderr.write("Error: No such container\n")
                return 1
            c["status"] = "exited"
            self._out(a[3] + "\n")
            return 0
        if a[0:1] == ["rm"] and len(a) == 2:
            c = cs.get(a[1])
            if not c or c["status"] in ("running", "paused", "restarting"):
                sys.stderr.write("Error: cannot remove\n")
                return 1
            del cs[a[1]]
            self._out(a[1] + "\n")
            return 0
        if a[:2] == ["volume", "inspect"] and len(a) == 3:
            v = st["volumes"].get(a[2])
            if not v:
                sys.stderr.write(f"Error: No such volume: {a[2]}\n")
                return 1
            self._out(json.dumps([{"Name": v["name"], "Driver": v["driver"],
                                   "Options": v["options"] or None, "Labels": v["labels"] or None,
                                   "Mountpoint": f"/var/lib/docker/volumes/{v['name']}/_data"}]))
            return 0
        if a[:2] == ["volume", "rm"] and len(a) == 3:
            if a[2] not in st["volumes"]:
                sys.stderr.write("Error: No such volume\n")
                return 1
            if any(m["Name"] == a[2] for c in cs.values() for m in c["mounts"]):
                sys.stderr.write("Error: volume is in use\n")
                return 1
            del st["volumes"][a[2]]
            self._out(a[2] + "\n")
            return 0
        return None

    # -- devcontainer --------------------------------------------------------
    def devcontainer(self, launcher: str, args: list[str]) -> int:
        sc = self.sc
        if args == ["--version"]:
            w = self.extra.get("versionWrite")
            if w:
                open(w["path"], "a").write(w["text"])
            self._out(sc["devcontainer"]["version"] + "\n")
            return 0
        if not args or args[0] not in ("build", "up", "exec"):
            self.log("unexpected.log", [launcher] + args)
            sys.stderr.write("unexpected argv\n")
            return 125
        b = sc["devcontainer"][args[0]]
        o = self.extra.get(f"{args[0]}Override", {})
        b = {**b, **o}
        snap = self.extra.get("snapshot")
        if snap and args[0] in snap["on"]:
            files = {f: open(os.path.join(snap["dir"], f)).read() for f in os.listdir(snap["dir"])} if os.path.isdir(snap["dir"]) else {}
            json.dump({"files": files, "mode": oct(os.stat(snap["dir"]).st_mode & 0o777) if files else None},
                      open(snap["to"], "w"))
        if b["delayMillis"]:
            time.sleep(b["delayMillis"] / 1000)
        with self.lock_ctx():
            st = self.load()
            if b["effectOrder"] == "before_exit":
                self._dc_effect(st, args[0], b)
            self.save(st)
        if b["hang"]:
            self._hang(b["ignoreSigterm"])
        sys.stdout.write(b["stdout"])
        if self.extra.get("splitStderr") and b["stderr"]:
            h = len(b["stderr"]) // 2
            for part in (b["stderr"][:h], b["stderr"][h:]):
                sys.stderr.write(part)
                sys.stderr.flush()
                time.sleep(0.1)
        else:
            sys.stderr.write(b["stderr"])
        return b["exit"]

    def _hang(self, ignore_term: bool) -> None:
        def handler(sig, _f):
            self.log("signals.log", {"sig": signal.Signals(sig).name, "pgid": os.getpgid(0),
                                     "t": time.time()})
            if sig == signal.SIGINT or not ignore_term:
                os._exit(128 + sig)
        signal.signal(signal.SIGTERM, handler)
        signal.signal(signal.SIGINT, handler)
        while True:
            time.sleep(0.1)

    def _dc_effect(self, st: dict, sub: str, b: dict) -> None:
        eff = b["effect"]
        sc = self.sc
        if eff == "build_image":
            im = sc.get("buildResultImage")
            if im and all(i["id"] != im["id"] for i in st["images"]):
                st["images"].append(dict(im))
        elif eff in ("create_container", "start_container"):
            try:
                cid = json.loads(b["stdout"])["containerId"]
            except (ValueError, KeyError):
                cid = (next(iter(st["containers"]), None)
                       or next((c["id"] for c in sc["containers"]), None) or "c1" * 32)
            cid = self.extra.get("createId", cid)
            tmpl = next((c for c in sc["containers"] if c["id"] == cid), None)
            if eff == "start_container" and cid in st["containers"]:
                st["containers"][cid]["status"] = "running"
            else:
                c = dict(tmpl) if tmpl else self.synth(cid)
                c.pop("_seed", None)
                c["status"] = "running"
                c["createdAt"] = _now() if self.extra.get("freshCreatedAt", True) else c["createdAt"]
                st["containers"][cid] = c
                self._ensure_volumes(st, c)
            for other in self.extra.get("alsoStart", []):
                if other in st["containers"]:
                    st["containers"][other]["status"] = "running"
            for extra_c in self.extra.get("alsoCreate", []):
                st["containers"][extra_c["id"]] = dict(extra_c)

    def synth(self, cid: str) -> dict:
        x = self.extra
        return {"id": cid, "name": "/lc-minimal", "status": "running",
                "labels": x["labels"], "imageId": self.sc["images"][0]["id"] if self.sc["images"]
                else "sha256:" + "e1" * 32,
                "mounts": [{"Type": "volume", "Name": x["homeVolume"],
                            "Source": f"/var/lib/docker/volumes/{x['homeVolume']}/_data",
                            "Destination": HOME_MOUNT}],
                "networks": ["bridge"], "createdAt": _now()}


def main(role: str, sdir: str, launcher: str) -> None:
    eng = Engine(sdir)
    args = sys.argv[1:]
    entry = {"argv": [launcher] + args, "cwd": os.getcwd(), "env": sorted(os.environ),
             "start": time.time(), "pid": os.getpid(), "ppid": os.getppid(), "role": role,
             "path": os.environ.get("PATH")}
    # The child's own environment, when asked for by the scenario (J-LC-18).
    eng.log("calls.log", entry)
    code = eng.docker(launcher, args) if role == "docker" else eng.devcontainer(launcher, args)
    eng.log("ends.log", {"argv": [launcher] + args, "end": time.time(), "pid": os.getpid()})
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
