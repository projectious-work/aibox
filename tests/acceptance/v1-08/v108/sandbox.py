"""One journey's sandbox: project copy, fakes, policy, stores, and the runner of aibox."""

from __future__ import annotations

import copy
import getpass
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import contract as C
from .proc import InfrastructureError, Result, run

PY = os.path.realpath(sys.executable)
ENGINE_DIR = str(Path(__file__).resolve().parent)
DEFAULT_WAIT = 60


def canon(p: str) -> str:
    return os.path.realpath(p)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def subst(obj, mapping: dict[str, str]):
    """Replace placeholder strings recursively (keys of dicts are kept)."""
    if isinstance(obj, str):
        for k, v in mapping.items():
            obj = obj.replace(k, v)
        return obj
    if isinstance(obj, list):
        return [subst(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: subst(v, mapping) for k, v in obj.items()}
    return obj


class Sandbox:
    def __init__(self, aibox: str, work: str, name: str, *, project: str = "examples/minimal",
                 scenario: str | None = None, principal: str | None = None, keep: bool = False,
                 root_name: str = "ROOT"):
        self.aibox = aibox
        self.keep = keep
        self.base = canon(tempfile.mkdtemp(prefix=f"{name}-", dir=work))
        os.chmod(self.base, 0o700)
        self.parent = os.path.join(self.base, "p")
        self.root = os.path.join(self.parent, root_name)
        self.home = os.path.join(self.base, "home")
        self.state_home = os.path.join(self.base, "xdg-state")
        self.config_home = os.path.join(self.base, "xdg-config")
        self.fakes = os.path.join(self.base, "fakes")
        self.sdir = os.path.join(self.base, "fake-state")
        self.poldir = os.path.join(self.base, "pol")
        for d in (self.parent, self.home, self.state_home, self.config_home, self.fakes,
                  self.sdir, self.poldir):
            os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(self.fakes, 0o755)
        self.principal = principal or getpass.getuser()
        self.policy_path = os.path.join(self.poldir, "operator-policy.json")
        self.ops = os.path.join(self.state_home, "aibox", "operations")
        self.locks = os.path.join(self.state_home, "aibox", "locks")
        self.copy_project(project)
        self.config = os.path.join(self.root, ".devcontainer", "devcontainer.json")
        if not os.path.exists(self.config):
            self.config = os.path.join(self.root, ".devcontainer.json")
        self.sc: dict | None = None
        self.counter = 0
        self.compose_log = os.path.join(self.base, "compose-ran.log")
        self._launchers()
        if scenario:
            self.load_scenario(scenario)
        self.write_policy()

    # -- construction --------------------------------------------------------
    def copy_project(self, project: str) -> None:
        src = C.REPO / project if not os.path.isabs(project) else Path(project)
        if not src.exists():
            src = C.SPEC / project
        shutil.copytree(src, self.root, symlinks=True)

    def _launchers(self) -> None:
        for role in ("devcontainer", "docker"):
            p = os.path.join(self.fakes, role)
            Path(p).write_text(f'#!{PY} -I\nimport sys\nsys.path.insert(0, "{ENGINE_DIR}")\n'
                               f'import fake_engine\nfake_engine.main("{"docker" if role == "docker" else "devcontainer"}", '
                               f'"{self.sdir}", __file__)\n')
            os.chmod(p, 0o755)
        p = os.path.join(self.fakes, "compose")
        Path(p).write_text(f'#!{PY} -I\nopen("{self.compose_log}", "a").write("ran\\n")\n')
        os.chmod(p, 0o755)

    @property
    def runtime(self) -> str:
        return os.path.join(self.fakes, "docker")

    @property
    def devcontainer(self) -> str:
        return os.path.join(self.fakes, "devcontainer")

    @property
    def mapping(self) -> dict[str, str]:
        return {"<ROOT>": self.root, "<CONFIG>": self.config, C.GOLDEN_HOME: self.home_volume,
                "<POLICY>": self.policy_path}

    @property
    def home_volume(self) -> str:
        return C.home_volume(self.root, self.config)

    def load_scenario(self, sid: str, mutate=None, extra: dict | None = None) -> dict:
        sc = C.scenario(sid)
        if sc.get("definition"):
            self.replace_project(sc["definition"])
        self.sc_orig = copy.deepcopy(sc)
        res = subst(sc, {"<ROOT>": self.root, "<CONFIG>": self.config, C.GOLDEN_HOME: self.home_volume})
        res["extra"] = {"labels": {"devcontainer.local_folder": self.root,
                                   "devcontainer.config_file": self.config},
                        "homeVolume": self.home_volume}
        if extra:
            res["extra"].update(extra)
        if sid == "s17-compose-two-services":
            self.s17_realistic_members(res)
        if mutate:
            mutate(res)
        self.sc = res
        self.write_state()
        return res

    @staticmethod
    def s17_realistic_members(res: dict) -> None:
        """D13: frozen s17 gives every member the native home volume and only `bridge`, so r30/r31 and LC-344
        cannot be derived from it. The members carry what Compose creates: the project's home and data volumes,
        and the project's default network. Documented deviation; recorded for environment-lifecycle@v2."""
        for c in res.get("containers", []):
            if c.get("labels", {}).get("com.docker.compose.project") != "lcproj" or c["id"] not in (C.C1, C.C2):
                continue
            c["mounts"] = [{"Type": "volume", "Name": n, "Source": f"/var/lib/docker/volumes/{n}/_data", "Destination": d}
                           for n, d in (("lcproj_aibox-home-lc", "/home/aibox"), ("lcproj_dbdata", "/var/lib/postgresql/data"))]
            c["networks"] = ["lcproj_default"]

    def replace_project(self, definition: str) -> None:
        shutil.rmtree(self.root)
        self.copy_project(definition)
        self.config = os.path.join(self.root, ".devcontainer", "devcontainer.json")

    def write_state(self) -> None:
        for f in os.listdir(self.sdir):
            os.unlink(os.path.join(self.sdir, f))
        with open(os.path.join(self.sdir, "scenario.json"), "w") as fh:
            json.dump(self.sc, fh)
        self.policy_fingerprint = self.sc["engine"]["fingerprint"]
        self.write_policy()

    def set_extra(self, **kw) -> None:
        self.sc["extra"].update(kw)
        with open(os.path.join(self.sdir, "scenario.json"), "w") as fh:
            json.dump(self.sc, fh)

    def edit_state(self, fn) -> None:
        """Change the fake engine's live state (a container, a volume)."""
        p = os.path.join(self.sdir, "state.json")
        if not os.path.exists(p):
            from .fake_engine import Engine
            eng = Engine(self.sdir)
            st = eng.load()
        else:
            st = json.load(open(p))
        fn(st)
        json.dump(st, open(p, "w"))

    def state(self) -> dict:
        p = os.path.join(self.sdir, "state.json")
        if os.path.exists(p):
            return json.load(open(p))
        from .fake_engine import Engine
        return Engine(self.sdir).load()

    # -- policy --------------------------------------------------------------
    def policy_doc(self, **over) -> dict:
        doc = copy.deepcopy(C.load(C.FIX / "policy" / "operator-policy.valid.json"))
        doc["principal"] = self.principal
        doc["allowedRoots"] = [self.parent]
        doc["executables"] = {"devcontainer": self.devcontainer, "runtime": self.runtime,
                              "compose": os.path.join(self.fakes, "compose")}
        fp = getattr(self, "policy_fingerprint", C.FAKE_FINGERPRINT)
        doc["runtimeContexts"][0]["endpointFingerprint"] = fp
        doc.update(over)
        return doc

    @property
    def log_dir(self) -> str:
        """logging.fileSink.permittedRoot (LOG-014)."""
        return os.path.join(self.state_home, "aibox", "logs")

    def write_user_settings(self, **logging_keys) -> str:
        """The user settings file (JSON, CFG-014); logging.required is settable only here or in the system layer (CFG-003)."""
        d = os.path.join(self.config_home, "aibox")
        os.makedirs(d, mode=0o700, exist_ok=True)
        p = os.path.join(d, "settings.json")
        with open(p, "w") as fh:
            json.dump({"schemaVersion": "1", "logging": logging_keys}, fh)
        os.chmod(p, 0o600)
        return p

    def write_policy(self, doc: dict | None = None, mode: int = 0o600) -> str:
        doc = doc or self.policy_doc()
        Path(self.policy_path).write_text(json.dumps(doc, indent=2))
        os.chmod(self.policy_path, mode)
        return self.policy_path

    def grants_doc(self, *grants: dict, base: dict | None = None) -> dict:
        doc = copy.deepcopy(base) if base is not None else self.policy_doc()
        base = {"requester": "agent-1", "projectRoot": self.root, "configPath": self.config,
                "runtimeContext": "fake", "expiresAt": "2099-01-01T00:00:00Z"}
        doc["grants"] = [{**base, **g} for g in grants]
        return doc

    # -- running aibox -------------------------------------------------------
    def env(self, **extra) -> dict[str, str]:
        e = {"PATH": "/usr/bin:/bin", "HOME": self.home, "XDG_STATE_HOME": self.state_home,
             "XDG_CONFIG_HOME": self.config_home, "LANG": "C.UTF-8"}
        e.update(extra)
        return e

    def rid(self, prefix: str = "r") -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def common(self, rid: str | None = None, policy: bool = True, fmt: str = "json") -> list[str]:
        out = ["--project", self.root, "--runtime-context", "fake"]
        if policy:
            out += ["--policy", self.policy_path]
        out += ["--format", fmt, "--log-format", "jsonl", "--request-id", rid or self.rid()]
        return out

    def cmd(self, name: str, *extra: str, rid: str | None = None, common: bool = True,
            policy: bool = True, fmt: str = "json") -> list[str]:
        base = name.split(" ")
        return base + list(extra) + (self.common(rid, policy, fmt) if common else [])

    def run(self, argv: list[str], *, env: dict | None = None, cwd: str | None = None,
            timeout: float = DEFAULT_WAIT, stdin: bytes | None = None, **kw) -> Result:
        return run([self.aibox] + argv, env=env if env is not None else self.env(),
                   cwd=cwd or self.root, stdin=stdin, timeout=timeout, **kw)

    def spawn(self, argv: list[str], *, env: dict | None = None, cwd: str | None = None) -> "Live":
        return Live([self.aibox] + argv, env if env is not None else self.env(), cwd or self.root)

    def op(self, name: str, *extra: str, rid: str | None = None, **kw) -> "Outcome":
        argv = self.cmd(name, *extra, rid=rid)
        res = self.run(argv, **kw)
        return Outcome(self, res)

    def digest(self) -> str:
        """Read the digest with a status call; the fake engine's state (swap and fault counters) is
        restored afterwards so the probe never consumes a trigger meant for the step (T2)."""
        sp = os.path.join(self.sdir, "state.json")
        saved = open(sp, "rb").read() if os.path.exists(sp) else None
        o = self.op("status", rid=self.rid("dg"))
        d = (o.env or {}).get("inputDigest")
        self.reset_calls()
        if saved is not None:
            with open(sp, "wb") as fh:
                fh.write(saved)
        elif os.path.exists(sp):
            os.unlink(sp)
        return d or C.ZERO_DIGEST

    # -- fakes' logs ---------------------------------------------------------
    def _log(self, name: str) -> list[dict]:
        p = os.path.join(self.sdir, name)
        if not os.path.exists(p):
            return []
        with open(p) as fh:
            return [json.loads(x) for x in fh.read().splitlines() if x.strip()]

    def calls(self) -> list[dict]:
        return self._log("calls.log")

    def ends(self) -> list[dict]:
        return self._log("ends.log")

    def unexpected(self) -> list:
        return self._log("unexpected.log")

    def signals(self) -> list[dict]:
        return self._log("signals.log")

    def all_unexpected(self) -> list:
        """Every unexpected.log entry of the sandbox's life, including entries that reset_calls consumed (T-B2)."""
        return list(getattr(self, "_unexpected_seen", [])) + self.unexpected()

    def reset_calls(self) -> None:
        self._unexpected_seen = list(getattr(self, "_unexpected_seen", [])) + self.unexpected()
        for n in ("calls.log", "ends.log", "unexpected.log", "signals.log"):
            p = os.path.join(self.sdir, n)
            if os.path.exists(p):
                os.unlink(p)

    def norm_argv(self, entry: dict) -> list[str]:
        argv = list(entry["argv"])
        role = entry.get("role")
        out = ["<RUNTIME>" if role == "docker" else "<DEVCONTAINER>"] + argv[1:]
        res = []
        for a in out:
            a = a.replace(self.config, "<CONFIG>").replace(self.root, "<ROOT>")
            a = a.replace(self.runtime, "<RUNTIME>").replace(self.home_volume, C.GOLDEN_HOME)
            res.append(a)
        return res

    def norm_expected(self, calls: list[list[str]]) -> list[list[str]]:
        """The scenario's expectCalls hold substituted paths; normalize them as norm_argv does (T1)."""
        out = []
        for argv in calls:
            res = []
            for a in argv:
                a = a.replace(self.config, "<CONFIG>").replace(self.root, "<ROOT>")
                a = a.replace(self.runtime, "<RUNTIME>").replace(self.home_volume, C.GOLDEN_HOME)
                res.append(a)
            out.append(res)
        return out

    def norm_calls(self) -> list[list[str]]:
        return [self.norm_argv(c) for c in self.calls()]

    def subcommands(self, role: str | None = None) -> list[list[str]]:
        return [c["argv"][1:] for c in self.calls() if role in (None, c["role"])]

    def mutating(self) -> list[list[str]]:
        """Argument vectors (after the launcher) of the mutating calls."""
        out = []
        for c in self.calls():
            a = c["argv"][1:]
            if c["role"] == "docker" and a[:1] in (["stop"], ["rm"]) or a[:2] == ["volume", "rm"]:
                out.append(a)
            elif c["role"] == "devcontainer" and a[:1] in (["build"], ["up"], ["exec"]):
                out.append(a)
        return out

    # -- operations store ----------------------------------------------------
    def records(self) -> dict[str, dict]:
        out = {}
        if os.path.isdir(self.ops):
            for f in sorted(os.listdir(self.ops)):
                if f.endswith(".json"):
                    try:
                        out[f[:-5]] = json.load(open(os.path.join(self.ops, f)))
                    except ValueError:
                        out[f[:-5]] = {"_unparsable": True}
        return out

    def seed_record(self, rec: dict) -> None:
        os.makedirs(self.ops, mode=0o700, exist_ok=True)
        os.chmod(os.path.dirname(self.ops), 0o700)
        os.chmod(self.ops, 0o700)
        p = os.path.join(self.ops, rec["operationId"] + ".json")
        Path(p).write_text(json.dumps(rec))
        os.chmod(p, 0o600)

    def policy_digest(self) -> str:
        return sha(Path(self.policy_path).read_bytes())

    def make_record(self, op: str, rid: str, state: str, digest: str, *, root: str | None = None,
                    config: str | None = None, resources=None, completed=None, unknown=None,
                    step: str = "inspected", result: dict | None = None, created: str | None = None) -> dict:
        t = created or now_iso()
        rec = {"schemaVersion": "aibox.operation-record/v1", "operationId": rid,
               "requestFingerprint": sha(rid.encode()), "operation": op,
               "projectRoot": root or self.root, "configPath": config or self.config,
               "inputDigest": digest, "policyDigest": self.policy_digest(),
               "grantId": f"cli-{rid}", "createdAt": t, "updatedAt": t, "executor": "aibox",
               "state": state, "lastConfirmedStep": step, "resources": resources or [],
               "completedEffects": completed or [], "unknownEffects": unknown or []}
        if result is not None:
            rec["result"] = result
        return rec

    # -- normalization -------------------------------------------------------
    def normalize(self, doc):
        text = json.dumps(doc)
        text = text.replace(self.config, "/ROOT/.devcontainer/devcontainer.json")
        text = text.replace(self.root, "/ROOT").replace(self.home_volume, C.GOLDEN_HOME)
        out = json.loads(text)

        def walk(n):
            if isinstance(n, dict):
                for k, v in list(n.items()):
                    if k == "recordedInputDigest" and isinstance(v, str):
                        n[k] = "sha256:" + "1" * 64     # T5: golden r05 keeps the two digests distinct
                    elif k == "currentInputDigest" and isinstance(v, str):
                        n[k] = "sha256:" + "2" * 64
                    elif k == "inputDigest" and isinstance(v, str):
                        n[k] = C.ZERO_DIGEST
                    elif k == "observedAt":
                        n[k] = C.INDEX["normalization"]["observedAt"]
                    else:
                        walk(v)
            elif isinstance(n, list):
                for x in n:
                    walk(x)
        walk(out)
        return out

    def cleanup(self) -> None:
        if not self.keep:
            for dp, dn, fn in os.walk(self.base):
                os.chmod(dp, 0o700)
            shutil.rmtree(self.base, ignore_errors=True)


class Outcome:
    """The parsed result of one CLI call."""

    def __init__(self, sb: Sandbox, res: Result):
        self.sb, self.res = sb, res
        self.env = self._envelope(res.out)
        self.events = parse_events(res.err)

    @staticmethod
    def _envelope(out: str):
        lines = [l for l in out.splitlines() if l.strip()]
        if len(lines) == 1:
            try:
                d = json.loads(lines[0])
                return d if isinstance(d, dict) else None
            except ValueError:
                return None
        return None

    @property
    def exit(self):
        return self.res.exit

    @property
    def outcome(self):
        return (self.env or {}).get("outcome")

    @property
    def code(self):
        return ((self.env or {}).get("error") or {}).get("code")

    @property
    def data(self) -> dict:
        return (self.env or {}).get("data") or {}

    @property
    def warnings(self):
        return (self.env or {}).get("warnings")

    def brief(self) -> str:
        return f"exit={self.exit} outcome={self.outcome} code={self.code}"


def parse_events(err: str) -> list[dict]:
    ev = []
    for line in err.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and "event" in d:
            ev.append(d)
    return ev


class Live:
    """A running aibox process whose stderr events can be waited for."""

    def __init__(self, argv, env, cwd, stdin=subprocess.DEVNULL):
        self.argv = argv
        self.p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=stdin, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, start_new_session=True)
        self.err_lines: list[str] = []
        self.out_chunks: list[bytes] = []
        self._t1 = threading.Thread(target=self._rd_err, daemon=True)
        self._t2 = threading.Thread(target=self._rd_out, daemon=True)
        self._t1.start()
        self._t2.start()

    def _rd_err(self):
        for line in self.p.stderr:
            self.err_lines.append(line.decode(errors="replace"))

    def _rd_out(self):
        self.out_chunks.append(self.p.stdout.read())

    def wait_event(self, pred, timeout: float = 20) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for line in list(self.err_lines):
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if pred(d):
                    return True
            if self.p.poll() is not None:
                break
            time.sleep(0.05)
        return False

    def signal(self, name: str) -> None:
        self.p.send_signal(getattr(signal, name))

    def finish(self, timeout: float = 60) -> Result:
        try:
            self.p.wait(timeout=timeout)
            to = False
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
            to = True
        self._t1.join(5)
        self._t2.join(5)
        return Result(self.argv, "", {}, None if to else self.p.returncode, b"".join(self.out_chunks),
                      "".join(self.err_lines).encode(), to)


def is_dc_child_started(d: dict) -> bool:
    return d.get("event") == "child.started" and d.get("childTool") == "devcontainer" and \
        (d.get("fields") or {}).get("subcommand") in ("build", "up", "exec")
