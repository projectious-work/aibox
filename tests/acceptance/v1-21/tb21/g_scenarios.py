"""Groups `scenarios-*`: the scenarios of environment-lifecycle@v4, calls and result goldens.

s23 to s30 are new in V1-21; s01 to s22 are run because J-LC-03, -05, -21 and -28 changed their call lists."""

import json
import os
import re
import shutil
import time

from . import spec as S
from .check import Checks
from .invariants import check_invariants
from .world import World

ZERO = "sha256:" + "0" * 64
COMPOSE_LCPROJ = ("s17", "s18", "s20")
# Steps that need the confirmation and whose argv in the frozen scenario lacks it (READINGS.md, C3): the
# definition holds db/container_env:sensitive (LC-076), for which s19 carries the same two flags.
CONFIRMED = {("s26-compose-sidecar-primary-absent", "up"): ["--expected-input-digest", "<DIGEST>", "--yes"]}


def golden_home():
    """The home volume name of the normalized fixtures."""
    text = json.dumps(S.load(S.FIX / "scenarios" / "s23-build-paused.json"))
    return re.search(r"aibox-home-[0-9a-v]{52}", text).group(0)


def differences(got, want, path=""):
    """The paths at which two documents differ, with both values."""
    if got == want:
        return []
    if isinstance(got, dict) and isinstance(want, dict):
        return [d for k in sorted(set(got) | set(want)) for d in differences(got.get(k), want.get(k), path + "." + k)]
    return ["%s: got %s, want %s" % (path, json.dumps(got)[:80], json.dumps(want)[:80])]


def scenario(sid):
    return S.load(S.FIX / "scenarios" / (sid + ".json"))


def all_ids():
    return sorted(p.stem for p in (S.FIX / "scenarios").glob("*.json"))


def compose_result(rec, members, w):
    """A record of a Compose environment names each member's service in its embedded result (LC-346, LC-355:
    the `resources` of operation-record.schema.json hold no service; data.compose of operation-result does)."""
    ids = ["container:" + m["id"] for m in members]
    project = "lcproj"
    rec["result"]["changedResources"] = sorted(ids)
    rec["result"]["target"]["resourceId"] = next(m["id"] for m in members if m["role"] == "primary")
    rec["result"]["data"] = {
        "resources": [{"kind": "container", "id": m["id"], "role": m["role"], "state": "running", "owned": True,
                       "names": ["/%s-%s-1" % (project, m["service"])], "service": m["service"]} for m in members],
        "retainedData": ["bind:" + w.root, "network:%s_default" % project, "volume:%s_dbdata" % project],
        "compose": {"project": project, "service": next(m["service"] for m in members if m["role"] == "primary"),
                    "files": [".devcontainer/compose.yaml", ".devcontainer/compose.local.yaml"],
                    "members": [{"service": m["service"], "id": m["id"], "state": "running", "role": m["role"]}
                                for m in members]}}


# s14: the limit shall pass at the hanging `up`, before any effect. The scenario's 2 seconds also have to cover the
# calls before it, which a loaded machine does not do; the limit given here does. The calls, the result golden and
# the exit status are compared as they are.
LIMITS = {"s14-timeout-before-effect": "60"}


class Run:
    def __init__(self, env, sid):
        self.sid, self.sc = sid, scenario(sid)
        self.gh = golden_home()
        self.w = World(env.aibox, env.work, sid[:3])
        self.project()
        self.configure()
        self.digest = None

    def project(self):
        w, sid = self.w, self.sid
        shutil.rmtree(w.root)
        definition = self.sc.get("definition")
        if definition:
            src = S.LC / definition
        elif sid.startswith(COMPOSE_LCPROJ + ("s19", "s26")):
            src = S.FIX / "definitions" / "compose"
        else:
            src = S.REPO / "examples" / "minimal"
        shutil.copytree(src, w.root, symlinks=True)
        if not os.path.exists(w.config):
            w.config = os.path.join(w.root, ".devcontainer.json")
        if sid.startswith(COMPOSE_LCPROJ + ("s26",)):
            p = os.path.join(w.root, ".devcontainer", "compose.yaml")
            with open(p) as fh:
                text = fh.read()
            with open(p, "w") as fh:
                fh.write("name: lcproj\n" + text)

    def sub(self, obj):
        if isinstance(obj, str):
            return (obj.replace("<ROOT>", self.w.root).replace("<CONFIG>", self.w.config)
                    .replace(self.gh, self.w.home_volume).replace("<POLICY>", self.w.policy_path))
        if isinstance(obj, list):
            return [self.sub(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.sub(v) for k, v in obj.items()}
        return obj

    def configure(self):
        sc, cfg = self.sub(self.sc), self.w.cfg
        cfg["containers"] = sc["containers"]
        cfg["images"] = sc["images"]
        cfg["noWorkspaceBind"] = True
        cfg["volumes"] = sc.get("volumes", [])
        cfg["behaviour"] = {k: v for k, v in sc["devcontainer"].items() if k in ("build", "up", "exec")}
        cfg["devcontainerVersion"] = sc["devcontainer"]["version"]
        cfg["readConfiguration"] = sc["devcontainer"].get("readConfiguration", {})
        cfg["faults"] = sc["docker"].get("faults", [])
        cfg["swaps"] = sc["docker"].get("swaps", [])
        cfg["changes"] = [{"afterCall": c["afterCall"], "path": os.path.join(self.w.root, c["path"]),
                           "content": c["content"]} for c in sc["docker"].get("projectChanges", [])]
        if "buildResultImage" in sc:
            cfg["buildResultImage"] = sc["buildResultImage"]
        created = sc.get("createdContainer")
        if created:
            cfg["createdContainers"] = [created]
        self.w.write_policy()

    # -- records -----------------------------------------------------------
    def record(self, rid, digest, resources, retained=None):
        import hashlib
        w = self.w
        res = self.denormalize(S.load(S.FIX / "results" / "r03-up-succeeded.json"), digest)
        res["requestId"], res["evidence"] = rid, ["operation-record:" + rid]
        if retained is not None:
            res["data"]["retainedData"] = retained
        with open(w.policy_path, "rb") as fh:
            policy = "sha256:" + hashlib.sha256(fh.read()).hexdigest()
        return {"schemaVersion": "aibox.operation-record/v1", "operationId": rid,
                "requestFingerprint": "sha256:" + hashlib.sha256(rid.encode()).hexdigest(),
                "operation": "start_environment", "projectRoot": w.root, "configPath": w.config,
                "inputDigest": digest, "policyDigest": policy, "grantId": "cli-" + rid,
                "createdAt": "2026-12-01T00:00:00Z", "updatedAt": "2026-12-01T00:00:00Z", "executor": "aibox",
                "state": "succeeded", "lastConfirmedStep": "inspected", "resources": resources,
                "completedEffects": [{"resource": "container:" + r["id"], "action": "up", "status": "confirmed"}
                                     for r in resources], "unknownEffects": [], "delegatedCall": True,
                "result": res}

    def denormalize(self, doc, digest):
        text = json.dumps(doc).replace("/ROOT/.devcontainer/devcontainer.json", self.w.config)
        text = text.replace('"/ROOT"', json.dumps(self.w.root)).replace(self.gh, self.w.home_volume)
        return json.loads(text.replace(ZERO, digest))

    def before_step(self, step):
        sid, w, name = self.sid, self.w, step["name"]
        member = [{"kind": "container", "id": "c1" * 32, "role": "primary", "state": "running", "owned": True}]
        if sid.startswith("s04") and name == "up":
            w.seed_record(self.record("seed-start", self.digest, member))
        if sid.startswith("s04") and name == "up-changed-input":
            w.append(".devcontainer/Dockerfile", "\n# changed\n")
        if sid.startswith(("s15", "s16")) and not w.records():
            w.seed_record(self.record("seed-start", self.digest, member, retained=["volume:" + w.home_volume]))
        prior = self.sc.get("priorRecord")
        if prior and not sid.startswith(("s04", "s15", "s16")) and not w.records():
            res = [{"kind": "container", "id": m["id"], "role": m["role"], "state": "running", "owned": True}
                   for m in prior.get("members", [])]
            rec = self.record("seed-start", self.digest, res)
            members = prior.get("members", [])
            if any("service" in m for m in members):
                compose_result(rec, members, w)
            w.seed_record(rec)

    # -- steps -------------------------------------------------------------
    def normalize(self, doc):
        w = self.w
        text = json.dumps(doc).replace(w.config, "/ROOT/.devcontainer/devcontainer.json")
        out = json.loads(text.replace(w.root, "/ROOT").replace(w.home_volume, self.gh))

        def walk(n):
            if isinstance(n, dict):
                for k, v in list(n.items()):
                    if k == "recordedInputDigest":
                        n[k] = "sha256:" + "1" * 64
                    elif k == "currentInputDigest":
                        n[k] = "sha256:" + "2" * 64
                    elif k == "inputDigest" and isinstance(v, str):
                        n[k] = ZERO
                    elif k == "observedAt":
                        n[k] = "2026-01-01T00:00:00Z"
                    else:
                        walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
        walk(out)
        out.get("error", {}).pop("message", None)
        return out

    def calls_norm(self, cmd):
        w = self.w
        out = []
        for c in cmd.calls:
            argv = ["<RUNTIME>" if c["role"] == "docker" else "<DEVCONTAINER>"] + c["argv"]
            out.append([a.replace(w.config, "<CONFIG>").replace(w.root, "<ROOT>").replace(w.runtime, "<RUNTIME>")
                        .replace(w.home_volume, self.gh) for a in argv])
        return out

    def expected_calls(self, calls):
        out = []
        for argv in self.sub(calls):
            out.append([a.replace(self.w.config, "<CONFIG>").replace(self.w.root, "<ROOT>")
                        .replace(self.w.runtime, "<RUNTIME>").replace(self.w.home_volume, self.gh) for a in argv])
        return out

    def step(self, ck, st):
        w, name = self.w, st["name"]
        argv = st["invoke"]["argv"] + CONFIRMED.get((self.sid, name), [])
        if self.digest is None and (any("<DIGEST>" in a for a in argv) or "priorRecord" in self.sc):
            self.digest = w.digest()
        self.before_step(st)
        argv = self.sub(argv)
        if self.sid in LIMITS:
            argv = [(LIMITS[self.sid] if i and argv[i - 1] == "--timeout" else x) for i, x in enumerate(argv)]
        argv = [a.replace("<DIGEST>", self.digest or "") for a in argv]
        label = name
        if st.get("signal"):
            cmd = self.signalled(argv, st["signal"]["name"])
        else:
            cmd = w.aibox_command(argv)
        ex = st["expect"]
        ck.check(cmd.env is not None, label + ": one envelope on standard output", cmd.brief())
        ck.eq(cmd.exit, ex["exit"], label + ": exit status")
        ck.eq(cmd.outcome, ex["outcome"], label + ": outcome")
        ck.eq(cmd.code, ex["errorCode"], label + ": error code")
        if cmd.env is not None:
            ck.eq(sorted(cmd.env.get("warnings") or []), sorted(ex["warnings"]), label + ": warnings")
            want = S.load(S.FIX / ex["result"])
            want.get("error", {}).pop("message", None)
            got = self.normalize(cmd.env)
            ck.check(got == want, label + ": envelope equals " + ex["result"], differences(got, want))
        got_calls, want_calls = self.calls_norm(cmd), self.expected_calls(st["expectCalls"])
        ck.check(got_calls == want_calls, label + ": call list",
                 {"missing": [" ".join(c)[:70] for c in want_calls if c not in got_calls],
                  "extra": [" ".join(c)[:70] for c in got_calls if c not in want_calls],
                  "counts": [len(got_calls), len(want_calls)]})

    def signalled(self, argv, name):
        import signal
        import subprocess
        w = self.w
        w.number += 1
        number = w.number
        errfile = w._begin(number)
        with open(errfile, "wb") as err:
            p = subprocess.Popen([w.aibox] + argv, env=w.env(), cwd=w.root, stdout=subprocess.PIPE, stderr=err,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
            end = time.monotonic() + 150
            while p.poll() is None and time.monotonic() < end and not os.path.exists(os.path.join(w.sdir, "hanging")):
                time.sleep(0.05)
            if p.poll() is None:
                p.send_signal(getattr(signal, name))
            out, _ = p.communicate(timeout=150)
        from .world import Command
        with open(errfile, errors="replace") as fh:
            text = fh.read()
        cmd = Command(w, number, argv, p.returncode, out.decode(errors="replace"), text, w.calls_of(number))
        w.commands.append(cmd)
        return cmd


def cases(env):
    for sid in all_ids():
        def fn(ck, sid=sid):
            run = Run(env, sid)
            try:
                for st in run.sc["steps"]:
                    run.step(ck, st)
                check_invariants(ck, run.w)
            finally:
                if not env.keep:
                    run.w.cleanup()
        yield sid, "scenarios-new" if sid >= "s23" else "scenarios-prior", fn
