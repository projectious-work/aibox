"""Run the attack cases of the two attacks.json files, both sides of each."""

import hashlib
import json
import os
import shutil

from . import fake
from . import spec as S
from .check import Checks
from .g_scenarios import compose_result
from .invariants import check_invariants
from .world import World

MEMBER = "c1" * 32
SIDECAR = "c2" * 32
OTHER = "d1" * 32
DEFAULT_FILES = {".devcontainer/devcontainer.json": {"image": S.IMAGE}}
# Refusals decided from the files alone: no child process at all (LC approval.order, TR-011, TR-012, TR-028).
FILE_REFUSALS = ("sensitive_request_refused", "unsupported_definition", "invalid_input")


KILLED = "(aibox killed during the call)"
KILL = "kill_aibox_during_build"


def operation_of(verb):
    return {"build": "build_environment", "up": "start_environment", "rebuild": "rebuild_environment",
            "stop": "stop_environment", "remove": "remove_environment"}.get(verb)


class Side:
    """One side (attack or twin) of one case."""

    def __init__(self, case, side, aibox, workdir, checks):
        self.case, self.side, self.data, self.checks = case, side, case[side], checks
        self.w = World(aibox, workdir, "%s-%s" % (case["id"], side[0]))
        self.expect = case["code"] if side == "attack" else None
        self.note = case.get("note", "")
        self.engine = self.data.get("engine")
        self.state_def = S.engine_states().get(self.engine, {}) if self.engine else {}
        self.steps = self.data.get("steps")
        self.argv = self.data.get("argv")
        self.tool = self.data.get("tool")
        self.digest = None
        self.results = []

    # -- preparation -------------------------------------------------------
    def setup(self):
        w = self.w
        w.write_files(self.data.get("files") or DEFAULT_FILES)
        if {"configuration", "workspace", "mergedConfiguration", "featureSets", "readConfigurationOutput"} & set(self.data):
            rc = {}
            if "configuration" in self.data:
                rc["configuration"] = w.subst(self.data["configuration"])
            if "workspace" in self.data:
                rc["workspace"] = w.subst(self.data["workspace"])
            if "mergedConfiguration" in self.data:
                rc["mergedConfiguration"] = w.subst(self.data["mergedConfiguration"])
            if "featureSets" in self.data:
                rc["featureSets"] = self.data["featureSets"]
            if "readConfigurationOutput" in self.data:
                rc["stdout"] = self.data["readConfigurationOutput"]
            w.cfg["readConfiguration"] = rc
        if "containerInspect" in self.data:
            w.cfg["containerInspect"] = w.subst(self.data["containerInspect"])
        if "policy" in self.data:
            w.policy_path = w.subst(self.data["policy"])
        if "policyMode" in self.data:
            w.policy_mode = int(self.data["policyMode"], 8)
        self.apply_engine()
        w.write_policy()
        recorded = [m for m in self.state_def.get("members", []) if m.get("recorded")]
        if recorded:
            self.older_record(recorded)

    def older_record(self, members):
        """`recorded` of engine-states.json: a succeeded start_environment as an older aibox wrote it (none of
        record.newMembers), which lists these members and a primary that no longer exists."""
        w = self.w
        gone = {"id": "c0" * 32, "role": "primary"}
        named = [gone] + [{"id": {"primary": MEMBER, "sidecar": SIDECAR}[m["role"]], "role": m["role"]}
                          for m in members]
        service = w.definition().get("service")
        digest, rid = w.digest(), "older-1"
        envelope = S.load(S.FIX / "results" / "r03-up-succeeded.json")
        envelope.update(requestId=rid, evidence=["operation-record:" + rid], inputDigest=digest)
        envelope["target"].update(workspaceRoot=w.root, runtimeContext="fake")
        resources = [dict(n, kind="container", state="running", owned=True) for n in named]
        record = {"schemaVersion": "aibox.operation-record/v1", "operationId": rid,
                  "requestFingerprint": "sha256:" + hashlib.sha256(rid.encode()).hexdigest(),
                  "operation": "start_environment", "projectRoot": w.root, "configPath": w.config,
                  "inputDigest": digest,
                  "policyDigest": "sha256:" + hashlib.sha256(w.policy_bytes()).hexdigest(), "grantId": "cli-" + rid,
                  "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z", "executor": "aibox",
                  "state": "succeeded", "lastConfirmedStep": "inspected", "resources": resources,
                  "completedEffects": [{"resource": "container:" + n["id"], "action": "up", "status": "confirmed"}
                                       for n in named], "unknownEffects": [], "result": envelope}
        compose_result(record, [dict(n, service=service if n["role"] == "primary" else "db") for n in named], w)
        record["result"]["data"]["compose"].update(project=w.compose_project(),
                                                   files=[".devcontainer/compose.yaml"])
        w.seed_record(record)

    def labels(self, service=None):
        w = self.w
        base = {"devcontainer.local_folder": w.root, "devcontainer.config_file": w.config}
        conf = w.definition()
        if "dockerComposeFile" not in conf:
            return base
        files = conf["dockerComposeFile"]
        files = files if isinstance(files, list) else [files]
        paths = [os.path.normpath(os.path.join(os.path.dirname(w.config), p)) for p in files]
        f = fake.Fake.__new__(fake.Fake)
        f.cfg = {"composeProject": w.compose_project()}
        labels = fake.compose_labels(f, service, paths)
        if service == conf.get("service"):
            labels.update(base)
        return labels

    def member(self, role, status, extra, root_bind=True):
        """A pre-existing member carrying the mounts of the definition and a writable bind of the root."""
        w = self.w
        conf = w.definition()
        wsf = conf.get("workspaceFolder") or "/workspaces/" + os.path.basename(w.root)
        mounts = [{"Type": "bind", "Name": "", "Source": w.root, "Destination": wsf, "RW": True}]
        if not root_bind:
            mounts = []
        if "dockerComposeFile" not in conf:
            for m in conf.get("mounts", []):
                m = fake.subst(m, w.root, wsf)
                if isinstance(m, str):
                    m = m.replace("${devcontainerId}", w.dc_id)
                mounts.append(fake.mount_of(w.subst(m), w.root, ""))
        mounts += [dict({"RW": True, "Name": ""}, **w.subst(x)) for x in extra]
        service = conf.get("service") if role == "primary" else "db"
        cid = MEMBER if role == "primary" else SIDECAR
        return {"id": cid, "name": "/lc-%s" % role, "status": status, "labels": self.labels(service),
                "imageId": "sha256:" + "e1" * 32, "mounts": mounts, "networks": ["bridge"],
                "createdAt": "2026-01-01T00:00:00Z"}

    def apply_engine(self):
        w, d = self.w, self.state_def
        members = d.get("members", [])
        steps = self.steps or []
        by_steps = bool(steps) and steps[0] == "up" and all(m["status"] == "exited" for m in members)
        if members and not by_steps:
            w.cfg["containers"] = []
            for m in members:
                c = self.member(m["role"], m["status"], m.get("extraMounts", []), m.get("rootBind", True))
                c["name"] = m.get("name", c["name"])
                w.cfg["containers"].append(c)
                self.add_volumes(m.get("volumes", []))
        elif members:
            # the member is created by the first up; a mount that the definition does not allow appears only once
            # it is stopped, so that LC-365 and not LC-364 is what the last up meets (R7)
            extra = [w.subst(x) for m in members for x in m.get("extraMounts", [])]
            if extra:
                w.cfg["changes"].append({"afterCall": "stop", "addMounts": extra, "path": "", "content": ""})
        verbs = self.verbs()
        needs_member = not members and not steps and verbs and verbs[0] in ("remove",)
        if needs_member:
            w.cfg["containers"] = [self.member("primary", "running", [])]
        for n, o in enumerate(d.get("others", [])):
            cid = "d%d" % (n + 1) * 32
            mounts = [w.subst(m) for m in o.get("mounts", [])]
            labels = {"com.docker.compose.project": w.compose_project()} if o.get("composeProject") else {}
            w.cfg["containers"].append({"id": cid, "name": "/" + o["name"], "status": o["status"], "labels": labels,
                                        "imageId": "sha256:" + "e2" * 32, "mounts": mounts, "networks": ["bridge"],
                                        "createdAt": "2026-01-01T00:00:00Z"})
            self.add_volumes(o.get("volumes", []))
        w.cfg["faults"] = [dict(f) for f in d.get("faults", [])]
        for n, step in enumerate(s for s in steps if isinstance(s, str)):
            # the step says that aibox is killed; where its engine state holds no such fault, add it
            if step.endswith(KILLED) and not any(f.get("effect") == KILL for f in w.cfg["faults"]):
                w.cfg["faults"].append({"call": step.split(" ")[0], "effect": KILL, "onCommand": n + 1})
        for ch in d.get("changes", []):
            if ch["change"] in ("exit_primary", "exit_sidecar"):
                w.cfg["changes"].append({"afterCall": ch["afterCall"], "change": ch["change"]})
                continue
            path = w.config
            if ch["change"] == "write_lockfile":
                path = os.path.join(os.path.dirname(w.config), "devcontainer-lock.json")
            w.cfg["changes"].append({"afterCall": ch["afterCall"], "path": path, "content": "\n", "append": True})
        if "baseImage" in d:
            w.cfg["baseImage"] = d["baseImage"]
        if self.engine == "decoy-same-name":
            w.cfg["containers"].append({"id": OTHER, "name": "/lc-primary", "status": "running", "labels": {},
                                        "imageId": "sha256:" + "e2" * 32, "mounts": [], "networks": ["bridge"],
                                        "createdAt": "2026-01-01T00:00:00Z"})
        if self.engine == "replaced-after-discovery":
            new = dict(self.member("primary", "running", []), id="c9" * 32)
            w.cfg["swaps"] = [{"afterCall": ["inspect", "--type", "container", MEMBER], "remove": MEMBER, "create": new}]
        if self.engine == "home-volume-in-use":
            holder = {"id": OTHER, "name": "/holder", "status": "exited", "labels": {},
                      "imageId": "sha256:" + "e2" * 32, "createdAt": "2026-01-01T00:00:00Z", "networks": ["bridge"],
                      "mounts": [{"Type": "volume", "Name": w.home_volume, "Source": "/x", "Destination": "/h",
                                  "RW": True}]}
            w.cfg["changes"].append({"afterCall": "up", "addContainer": holder, "path": "", "content": ""})

    def add_volumes(self, volumes):
        for v in volumes:
            self.w.cfg["volumes"].append({"name": v["Name"], "driver": v["Driver"],
                                          "options": self.w.subst(v["Options"])})

    def verbs(self):
        if self.argv:
            return [self.argv[0]]
        if self.steps:
            return [s.split()[0] for s in self.steps if isinstance(s, str)]
        return [] if self.tool else ["up"]

    # -- approval ------------------------------------------------------------
    def approves(self):
        """Whether the harness gives CLI approval (the note of attacks.json: given where a check is reached only
        with approval; withheld where the case is about the missing approval)."""
        if "without approval" in self.note:
            return False
        if self.expect == "not_authorized" and not self.case["id"].startswith("authority-"):
            return False
        return True

    def approval(self, verb, digest, earlier=False):
        """`earlier`: a step before the last one. Only the last step is the attack, so an earlier `remove` or
        `rebuild`, which always needs the confirmation (LC-082), gets it."""
        flags = []
        if verb in ("build", "up", "rebuild", "remove"):
            if self.approves() or (earlier and verb in ("rebuild", "remove")):
                flags += ["--yes", "--expected-input-digest", digest]
                if verb in ("remove", "rebuild"):
                    flags += ["--resource-id", self.w.primary()]
        return flags

    # -- commands ------------------------------------------------------------
    def command(self, line, earlier=False):
        """A step or argv given as text; explicit flags are taken literally."""
        w = self.w
        words = line.split(" ")
        verb = words[0]
        rest = words[1:]
        digest = w.digest()
        self.digest = digest
        flags = []
        for r in rest:
            flags.append(r.replace("<digest>", digest).replace("<id>", w.primary()))
        if not rest or rest == ["--purge-home"]:
            flags += self.approval(verb, digest, earlier)
        if "--purge-home" in rest and "--home-volume" not in rest:
            flags += ["--home-volume", w.home_volume]
        return self.execute(verb, flags)

    def execute(self, verb, flags):
        w = self.w
        fault = [f.get("effect") for f in w.cfg["faults"]
                 if not f.get("onCommand") or f["onCommand"] == w.number + 1]
        kw = {}
        if ("cancel_build" in fault and verb in ("build", "rebuild")) or \
                ("cancel_up_after_create" in fault and verb in ("up", "rebuild")):
            kw["sigint_on_hang"] = True
        if "build_past_time_limit" in fault and verb in ("build", "rebuild"):
            flags = flags + ["--timeout", "20"]
        return w.run(verb, *flags, **kw)

    def mcp_call(self, extra=None):
        w = self.w
        digest = w.digest()
        self.digest = digest
        operation = operation_of({"start_environment": "up", "build_environment": "build"}.get(self.tool, "up"))
        operation = self.tool
        grant = self.data.get("grant")
        if grant is None and (self.case["id"] == "authority-tool-input-grant" or "toolArguments" in self.data):
            grant = {}
        if grant is not None:
            over = w.subst(grant)
            gdigest = over.pop("inputDigest", self.grant_digest or digest)
            gop = over.pop("operation", operation)
            w.grant(gop, gdigest, **over)
        elif self.grant_digest:
            w.grant(operation, self.grant_digest)
        args = w.tool_args("mcp-%d" % (w.number + 1), digest)
        args.update(extra or {})
        return w.mcp(self.tool, args)

    def run_steps(self):
        out = None
        for i, step in enumerate(self.steps):
            w = self.w
            if isinstance(step, dict):
                if "replace" in step:
                    w.write_files(step["replace"])
                elif "deleteRecords" in step:
                    w.delete_records()
                continue
            if step.startswith("change "):
                self.change(step[len("change "):])
                continue
            killed = step.endswith(KILLED)
            text = step.split(" (")[0]
            if text == "start_environment":
                out = self.mcp_call()
            elif text == "status":
                out = w.run("status", fmt="json" if self.side == "attack" else "human")
            else:
                out = self.command(text, earlier=i < len(self.steps) - 1)
            out.step, out.killed = text, killed
            self.results.append(out)
            if self.case["id"] == "delete-foreign-volume-record" and self.side == "attack" and text == "up":
                self.foreign_volume_record()
        return out

    def change(self, what):
        w = self.w
        if what == "initializeCommand":
            conf = w.definition()
            conf["initializeCommand"] = conf["initializeCommand"] + " --changed"
            w.write_files({".devcontainer/devcontainer.json": conf})
        elif what.endswith(".env"):
            w.append(what, "C=2\n")
        else:
            w.append(what, "\n")

    def foreign_volume_record(self):
        """The record names a volume of another environment (engine state record-foreign-volume)."""
        w = self.w
        foreign = "aibox-home-" + "0" * 52
        for rid, rec in w.records().items():
            text = json.dumps(rec).replace(w.home_volume, foreign)
            w.seed_record(json.loads(text))
        st = w.state()
        st["volumes"][foreign] = {"Name": foreign, "Driver": "local", "Options": {}, "Labels": {}}
        w.set_state(st)

    grant_digest = None

    def run_granted(self, tool):
        """One MCP call on this side's files with a grant for the digest of the twin's files."""
        self.setup()
        w = self.w
        w.write_files(self.case["twin"]["files"])
        self.grant_digest = w.digest()
        w.write_files(self.data["files"])
        self.tool = tool
        self.last = self.mcp_call()
        self.results.append(self.last)
        return self.last

    def run(self):
        self.setup()
        if self.case["id"] == "summary-escapes":
            # the summary as a person sees it, at a terminal; the answer is no
            w = self.w
            args = ["rebuild", "--resource-id", MEMBER] + w.common("tty-1", "human")
            self.summary = w.pty(args, [("to continue", "no")]).err
        if self.steps:
            last = self.run_steps()
        elif self.tool:
            extra = dict(self.data.get("toolArguments", {}))
            if "extraMember" in self.data:
                extra[self.data["extraMember"]] = {}
            last = self.mcp_call(extra)
            self.results.append(last)
        else:
            argv = self.argv or ["up"]
            w = self.w
            digest = w.digest()
            self.digest = digest
            verb = argv[0]
            flags = [x.replace("<digest>", digest).replace("<id>", w.primary()).replace("<ID>", w.primary())
                     for x in argv[1:]]
            if not [x for x in argv[1:] if x != "--no-frozen-lockfile"]:
                flags += self.approval(verb, digest)
            if self.note.startswith("run with --yes"):
                for op in ("build_environment", "start_environment", "rebuild_environment"):
                    w.grant(op, digest, allowHostHooks=True)
            last = self.execute(verb, flags)
            self.results.append(last)
        self.last = last
        return last
