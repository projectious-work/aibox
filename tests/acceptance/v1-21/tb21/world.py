"""One sandbox: project, fakes, policy, record store, and the commands run in it."""

import base64
import copy
import getpass
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

from . import fake
from . import spec as S

PY = os.path.realpath(sys.executable)
FAKE_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_ID = "FAKE:ENGN:0001"
WAIT = 150          # generous: the machine is shared and slow
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def devcontainer_id(root, config):
    obj = json.dumps({"devcontainer.config_file": config, "devcontainer.local_folder": root},
                     sort_keys=True, separators=(",", ":"))
    n = int.from_bytes(hashlib.sha256(obj.encode()).digest(), "big")
    digits = "0123456789abcdefghijklmnopqrstuv"
    out = ""
    while n:
        out = digits[n % 32] + out
        n //= 32
    return out.rjust(52, "0")


class Command:
    """What one aibox command did: its result and the calls of the fakes."""

    def __init__(self, world, number, argv, exit_code, out, err, calls, timed_out=False, envelope=None):
        self.world, self.number, self.argv = world, number, argv
        self.exit, self.out, self.err, self.calls, self.timed_out = exit_code, out, err, calls, timed_out
        self.env = envelope if envelope is not None else self._envelope(out)

    @staticmethod
    def _envelope(out):
        lines = [line for line in out.splitlines() if line.strip()]
        if len(lines) != 1:
            return None
        try:
            doc = json.loads(lines[0])
        except ValueError:
            return None
        return doc if isinstance(doc, dict) and "outcome" in doc else None

    @property
    def outcome(self):
        return (self.env or {}).get("outcome")

    @property
    def code(self):
        return ((self.env or {}).get("error") or {}).get("code")

    @property
    def message(self):
        return ((self.env or {}).get("error") or {}).get("message") or ""

    def brief(self):
        return "exit=%s outcome=%s code=%s msg=%s err=%s" % (
            self.exit, self.outcome, self.code, self.message[:200], "" if self.env else self.err[-300:])

    # -- calls ------------------------------------------------------------
    def docker(self, *verb):
        return [c["argv"] for c in self.calls if c["role"] == "docker" and c["argv"][: len(verb)] == list(verb)]

    def dc(self, sub):
        return [c["argv"] for c in self.calls if c["role"] == "devcontainer" and c["argv"][:1] == [sub]]

    def sequence(self):
        """The mutating and delegated calls, in order, as short names."""
        out = []
        for c in self.calls:
            a = c["argv"]
            if c["role"] == "docker" and a[:1] in (["pause"], ["unpause"], ["stop"], ["rm"]):
                out.append(a[0])
            elif c["role"] == "docker" and a[:2] == ["volume", "rm"]:
                out.append("volume-rm")
            elif c["role"] == "devcontainer" and a[:1] in (["build"], ["up"], ["exec"], ["read-configuration"]):
                out.append(a[0])
        return out

    def effects(self, allow_pause=False):
        skip = {"read-configuration"} | ({"pause", "unpause"} if allow_pause else set())
        return [x for x in self.sequence() if x not in skip]


class World:
    def __init__(self, aibox, workdir, name="w", harness=None, root_name="ROOT"):
        self.aibox, self.harness = aibox, harness
        self.base = os.path.realpath(tempfile.mkdtemp(prefix=name[:20] + "-", dir=workdir))
        os.chmod(self.base, 0o700)
        j = lambda *p: os.path.join(self.base, *p)
        self.parent = j("p")
        self.root = j("p", root_name)
        self.home, self.state_home, self.config_home = j("home"), j("state"), j("config")
        self.fakes, self.sdir, self.poldir = j("fakes"), j("fs"), j("pol")
        self.outside, self.host_dir = j("outside"), j("hostdir")
        for d in (self.parent, self.root, self.home, self.state_home, self.config_home, self.fakes,
                  self.sdir, self.poldir, self.outside, self.host_dir, j("outside", "sub")):
            os.makedirs(d, mode=0o700, exist_ok=True)
        open(j("outside", "sub", "f"), "w").close()
        self.config = os.path.join(self.root, ".devcontainer", "devcontainer.json")
        self.policy_path = os.path.join(self.poldir, "operator-policy.json")
        self.socket_path = j("engine-x.sock")
        self._make_socket()
        self.records_dir = os.path.join(self.state_home, "aibox", "operations")
        self.link_to_policy_dir = j("linkpol")
        os.symlink(self.poldir, self.link_to_policy_dir)
        open(os.path.join(self.poldir, "sibling"), "w").close()
        self.root_alias = j("rootalias")  # another spelling of the project root, from outside it
        os.symlink(self.root, self.root_alias)
        self.number = 0
        self.commands = []
        self.cfg = {"engine": {"id": ENGINE_ID, "endpoint": "unix://" + self.socket_path},
                    "buildResultImage": {"id": "sha256:" + "e1" * 32, "names": ["vsc-lc-minimal-0a1b2c:latest"],
                                         "architecture": "amd64", "os": "linux"},
                    "containers": [], "images": [], "volumes": [], "faults": [], "changes": [], "swaps": []}
        self.grants = []
        self.principal = getpass.getuser()
        self.policy_over = {}
        self.policy_mode = 0o600
        self._launchers()

    def _make_socket(self):
        old = os.getcwd()
        s = socket.socket(socket.AF_UNIX)
        try:
            os.chdir(self.base)
            s.bind("engine-x.sock")
        finally:
            os.chdir(old)
            s.close()

    def _launchers(self):
        for role, name in (("docker", "docker"), ("devcontainer", "devcontainer")):
            p = os.path.join(self.fakes, name)
            with open(p, "w") as fh:
                fh.write('#!%s -IB\nimport sys\nsys.path.insert(0, %r)\nimport fake\nfake.main(%r, %r, __file__)\n'
                         % (PY, FAKE_DIR, role, self.sdir))
            os.chmod(p, 0o755)
        p = os.path.join(self.fakes, "compose")
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\necho compose >> %s/compose-ran\n" % self.sdir)
        os.chmod(p, 0o755)

    # -- placeholders ------------------------------------------------------
    @property
    def runtime(self):
        return os.path.join(self.fakes, "docker")

    @property
    def devcontainer(self):
        return os.path.join(self.fakes, "devcontainer")

    @property
    def dc_id(self):
        return devcontainer_id(self.root, self.config)

    @property
    def home_volume(self):
        return "aibox-home-" + self.dc_id

    def mapping(self, extra=None):
        m = {"<root>": self.root, "<hostDir>": self.host_dir, "<outside>": self.outside,
             "<policyFile>": self.policy_path, "<policySibling>": os.path.join(self.poldir, "sibling"),
             "<policyParent>": self.poldir, "<stateDir>": self.state_home, "<engineSocket>": self.socket_path,
             "<launcherDir>": self.fakes, "<linkToPolicyDir>": self.link_to_policy_dir,
             "<stateDirFromHome>": os.path.relpath(self.state_home, self.home),
             "<stateDirFromComposeFolder>": os.path.relpath(self.state_home, os.path.dirname(self.config)),
             "<parentOfRoot>": self.parent, "<otherRoot>": os.path.join(self.parent, "other"),
             "<otherDigest>": "sha256:" + "b" * 64, "<past>": "2020-01-01T00:00:00Z", "<rootAlias>": self.root_alias,
             "<foreignId>": "f0" * 32, "<ROOT>": self.root, "<CONFIG>": self.config}
        m.update(extra or {})
        return m

    def subst(self, obj, extra=None):
        if isinstance(obj, str):
            for k, v in self.mapping(extra).items():
                obj = obj.replace(k, v)
            return obj
        if isinstance(obj, list):
            return [self.subst(x, extra) for x in obj]
        if isinstance(obj, dict):
            return {k: self.subst(v, extra) for k, v in obj.items()}
        return obj

    # -- project -----------------------------------------------------------
    def write_files(self, files):
        for rel, value in files.items():
            path = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.islink(path):
                os.unlink(path)
            elif os.path.isdir(path) and not (isinstance(value, dict) and "symlink" in value):
                pass
            elif os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.unlink(path)
            if isinstance(value, dict) and set(value) == {"symlink"}:
                os.symlink(self.subst(value["symlink"]), path)
                continue
            text = json.dumps(self.subst(value), indent=2) if isinstance(value, (dict, list)) else self.subst(value)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)

    def append(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:
            fh.write(text)

    def definition(self):
        return fake.load_json(self.config)

    def compose_project(self):
        return os.path.basename(self.root).lower() + "_devcontainer"

    # -- policy ------------------------------------------------------------
    def fingerprint(self):
        return "sha256:" + hashlib.sha256(("docker\n%s\n" % ENGINE_ID).encode()).hexdigest()

    def policy_doc(self):
        doc = copy.deepcopy(S.load(S.FIX / "policy" / "operator-policy.valid.json"))
        doc.update({"principal": self.principal, "allowedRoots": [self.parent],
                    "executables": {"devcontainer": self.devcontainer, "runtime": self.runtime,
                                    "compose": os.path.join(self.fakes, "compose")}})
        doc["runtimeContexts"][0]["endpointFingerprint"] = self.fingerprint()
        doc["grants"] = self.grants
        doc.update(self.policy_over)
        return doc

    def write_policy(self):
        os.makedirs(os.path.dirname(self.policy_path), exist_ok=True)
        with open(self.policy_path, "w") as fh:
            json.dump(self.policy_doc(), fh, indent=2)
        os.chmod(self.policy_path, self.policy_mode)

    def policy_bytes(self):
        with open(self.policy_path, "rb") as fh:
            return fh.read()

    def grant(self, operation, digest, **over):
        g = {"id": "g-%d" % (len(self.grants) + 1), "requester": "agent-1", "projectRoot": self.root,
             "configPath": self.config, "operation": operation, "inputDigest": digest, "runtimeContext": "fake",
             "expiresAt": "2099-01-01T00:00:00Z"}
        g.update(over)
        self.grants.append(g)
        self.write_policy()

    # -- fakes -------------------------------------------------------------
    def save_cfg(self):
        cfg = dict(self.cfg, root=self.root, config=self.config, composeProject=self.compose_project(),
                   devcontainerId=self.dc_id)
        with open(os.path.join(self.sdir, "config.json"), "w") as fh:
            json.dump(cfg, fh)

    def state(self):
        p = os.path.join(self.sdir, "state.json")
        if os.path.exists(p):
            with open(p) as fh:
                return json.load(fh)
        self.save_cfg()
        with open(os.path.join(self.sdir, "config.json")) as fh:
            return fake.initial_state(json.load(fh))

    def set_state(self, st):
        with open(os.path.join(self.sdir, "state.json"), "w") as fh:
            json.dump(st, fh)

    def log(self, name):
        try:
            with open(os.path.join(self.sdir, name)) as fh:
                return [json.loads(x) for x in fh if x.strip()]
        except OSError:
            return []

    def primary(self):
        st = self.state()
        cs = [c for c in st["containers"].values() if c.get("labels", {}).get("devcontainer.local_folder") == self.root]
        return cs[0]["id"] if cs else "c1" * 32

    def status_of(self, cid):
        c = self.state()["containers"].get(cid)
        return c["status"] if c else "absent"

    # -- records -----------------------------------------------------------
    def records(self):
        out = {}
        if os.path.isdir(self.records_dir):
            for f in sorted(os.listdir(self.records_dir)):
                if f.endswith(".json"):
                    with open(os.path.join(self.records_dir, f)) as fh:
                        out[f[:-5]] = json.load(fh)
        return out

    def seed_record(self, rec):
        os.makedirs(self.records_dir, mode=0o700, exist_ok=True)
        os.chmod(os.path.dirname(self.records_dir), 0o700)
        os.chmod(self.records_dir, 0o700)
        p = os.path.join(self.records_dir, rec["operationId"] + ".json")
        with open(p, "w") as fh:
            json.dump(rec, fh)
        os.chmod(p, 0o600)

    def delete_records(self):
        shutil.rmtree(self.records_dir, ignore_errors=True)

    # -- running -----------------------------------------------------------
    def env(self):
        return {"PATH": "/usr/bin:/bin", "HOME": self.home, "XDG_STATE_HOME": self.state_home,
                "XDG_CONFIG_HOME": self.config_home, "LANG": "C.UTF-8"}

    def common(self, rid, fmt="json", policy=None):
        return ["--project", self.root, "--runtime-context", "fake", "--policy", policy or self.policy_path,
                "--format", fmt, "--log-format", "jsonl", "--request-id", rid]

    def _begin(self, number):
        errfile = os.path.join(self.base, "stderr-%d" % number)
        self.save_cfg()
        for name, text in (("command", str(number)), ("stderr", errfile)):
            with open(os.path.join(self.sdir, name), "w") as fh:
                fh.write(text)
        hanging = os.path.join(self.sdir, "hanging")
        if os.path.exists(hanging):
            os.unlink(hanging)
        return errfile

    def calls_of(self, number):
        return [c for c in self.log("calls.log") if c["command"] == number]

    def aibox_command(self, argv, *, sigint_on_hang=False, env_extra=None, binary=None, record=True,
                      number=None):
        if number is None:
            self.number += 1
            number = self.number
        errfile = self._begin(number)
        env = dict(self.env(), **(env_extra or {}))
        with open(errfile, "wb") as err:
            p = subprocess.Popen([binary or self.aibox] + argv, env=env, cwd=self.root, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=err, start_new_session=True)
            if sigint_on_hang:
                end = time.monotonic() + WAIT
                while p.poll() is None and time.monotonic() < end:
                    if os.path.exists(os.path.join(self.sdir, "hanging")):
                        p.send_signal(signal.SIGINT)
                        break
                    time.sleep(0.05)
            timed_out = False
            try:
                out, _ = p.communicate(timeout=WAIT)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                out, _ = p.communicate()
                timed_out = True
        with open(errfile, errors="replace") as fh:
            text = fh.read()
        cmd = Command(self, number, argv, p.returncode, out.decode(errors="replace"), text,
                      self.calls_of(number), timed_out)
        if record:
            self.commands.append(cmd)
        return cmd

    def run(self, verb, *flags, rid=None, fmt="json", policy=None, **kw):
        rid = rid or "r%d" % (self.number + 1)
        return self.aibox_command(verb.split(" ") + list(flags) + self.common(rid, fmt, policy), **kw)

    def digest(self):
        """The input digest of the current files, read by `status`; the fakes' state is restored."""
        p = os.path.join(self.sdir, "state.json")
        saved = open(p, "rb").read() if os.path.exists(p) else None
        cmd = self.run("status", rid="dg%d" % (self.number + 1), number=0, record=False)
        for name in ("calls.log", "unexpected.log"):
            path = os.path.join(self.sdir, name)
            if name == "calls.log" and os.path.exists(path):
                kept = [c for c in self.log(name) if c["command"] != 0]
                with open(path, "w") as fh:
                    fh.writelines(json.dumps(c) + "\n" for c in kept)
        if saved is None:
            if os.path.exists(p):
                os.unlink(p)
        else:
            with open(p, "wb") as fh:
                fh.write(saved)
        return (cmd.env or {}).get("inputDigest") or "sha256:" + "0" * 64

    def pty(self, argv, inputs=(), timeout=WAIT):
        """stdin and stderr on a pseudo-terminal, stdout a pipe."""
        import pty
        import select
        self.number += 1
        number = self.number
        self._begin(number)
        master, slave = pty.openpty()
        p = subprocess.Popen([self.aibox] + argv, env=self.env(), cwd=self.root, stdin=slave, stderr=slave,
                             stdout=subprocess.PIPE, start_new_session=True)
        os.close(slave)
        seen, pending, end = b"", list(inputs), time.monotonic() + timeout
        while time.monotonic() < end:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                seen += data
                if pending and re.search(pending[0][0].encode(), seen, re.I):
                    os.write(master, (pending.pop(0)[1] + "\n").encode())
            elif p.poll() is not None:
                break
        timed_out = p.poll() is None and time.monotonic() >= end
        if timed_out:
            p.kill()
        out = p.stdout.read()
        p.wait(timeout=30)
        os.close(master)
        cmd = Command(self, number, argv, p.returncode, out.decode(errors="replace"),
                      seen.decode(errors="replace"), self.calls_of(number), timed_out)
        cmd.unused_inputs = pending
        self.commands.append(cmd)
        return cmd

    def mcp(self, tool, args, *, requester="agent-1", context="operator"):
        """One tools/call in its own server session. Returns a Command whose env is the structured result."""
        self.number += 1
        number = self.number
        errfile = self._begin(number)
        argv = ["mcp", "serve", "--context", context]
        if context == "operator":
            argv += ["--policy", self.policy_path, "--requester", requester]
        with open(errfile, "wb") as err:
            s = Mcp([self.aibox] + argv, self.env(), self.root, err)
            try:
                s.initialize()
                resp = s.request("tools/call", {"name": tool, "arguments": args})
            finally:
                code, out = s.close()
        with open(errfile, errors="replace") as fh:
            text = fh.read()
        cmd = Command(self, number, argv, code, out, text, self.calls_of(number), envelope=structured(resp) or {})
        cmd.response = resp
        self.commands.append(cmd)
        return cmd

    def tool_args(self, rid, digest, **more):
        a = {"requestId": rid, "projectRoot": self.root, "expectedInputDigest": digest, "runtimeContext": "fake"}
        a.update(more)
        return a

    def cleanup(self):
        for dp, _, _ in os.walk(self.base):
            try:
                os.chmod(dp, 0o700)
            except OSError:
                pass
        shutil.rmtree(self.base, ignore_errors=True)


class Mcp:
    def __init__(self, argv, env, cwd, stderr):
        self.p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=stderr)
        self.lines, self.messages, self.seq = [], {}, 0
        self.cond = threading.Condition()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line)
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            with self.cond:
                if "id" in doc:
                    self.messages[doc["id"]] = doc
                self.cond.notify_all()
        with self.cond:
            self.messages["eof"] = True
            self.cond.notify_all()

    def send(self, doc):
        try:
            self.p.stdin.write((json.dumps(doc) + "\n").encode())
            self.p.stdin.flush()
        except (OSError, ValueError):
            pass

    def request(self, method, params=None):
        self.seq += 1
        rid = self.seq
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        with self.cond:
            self.cond.wait_for(lambda: rid in self.messages or "eof" in self.messages, WAIT)
            return self.messages.get(rid, {"error": {"code": 0, "message": "no response"}})

    def initialize(self):
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "v121-acceptance", "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=WAIT)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.reader.join(10)
        return self.p.returncode, b"".join(self.lines).decode(errors="replace")


def structured(response):
    result = response.get("result")
    if not isinstance(result, dict):
        return None
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for item in result.get("content") or []:
        if item.get("type") == "text":
            try:
                doc = json.loads(item["text"])
            except ValueError:
                continue
            if isinstance(doc, dict):
                return doc
    return None
