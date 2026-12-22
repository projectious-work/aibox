"""One run's sandbox for doctor: project copy, temporary home/state, the fakes, the policy and the product runner."""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

from . import contract as C
from .core import Res, Tools, run, snapshot

PY = os.path.realpath(sys.executable)
HERE = str(Path(__file__).resolve().parent)
OBSERVED_AT = "2026-12-13T12:00:00Z"        # the clock of the golden results (AIBOX_TEST_DR_NOW)
ENGINE_ID = "FAKE:ENGN:0001"
PINNED_CLI = "0.89.0"
NOBODY = 65534


def fingerprint(engine_id: str) -> str:
    return "sha256:" + hashlib.sha256(f"docker\n{engine_id}\n".encode()).hexdigest()


class Box:
    def __init__(self, tools: Tools, name: str, *, project: Path | str | None = None, seams: bool = True, op_ctx: bool = False):
        self.t, self.seams = tools, seams
        self.base = os.path.realpath(tempfile.mkdtemp(prefix=f"{name[:24]}-", dir=str(tools.work)))
        os.chmod(self.base, 0o755)
        self.parent = os.path.join(self.base, "p")
        self.root = os.path.join(self.parent, "ROOT")
        self.home = os.path.join(self.base, "home")
        self.state = os.path.join(self.base, "state")
        self.droot = os.path.join(self.base, "droot")
        self.fakes = os.path.join(self.base, "fakes")
        self.sdir = os.path.join(self.base, "fake-state")
        self.poldir = os.path.join(self.base, "pol")
        for d in (self.parent, self.home, self.state, self.droot, self.fakes, self.sdir, self.poldir,
                  os.path.join(self.home, ".config"), os.path.join(self.home, ".cache")):
            os.makedirs(d, mode=0o755, exist_ok=True)
        if project is not None:
            src = Path(project) if os.path.isabs(str(project)) else C.DOC / "fixtures" / project
            shutil.copytree(src, self.root, symlinks=True)
        else:
            os.makedirs(self.root)
        self.policy_path = os.path.join(self.poldir, "operator-policy.json")
        self.facts: dict = {"devcontainerCli": "pinned", "engine": "up", "endpointChanged": False, "containers": [], "engineId": ENGINE_ID,
                            "endpoint": "unix:///var/run/docker.sock", "imageRef": "example/image:1", "imageId": "sha256:" + "e1" * 32}
        self.extra_env: dict = {}
        self.dropped = False
        self._launchers()
        self.write_policy()
        self._own()

    # -- construction ------------------------------------------------------------------------------------------------
    def _launchers(self):
        for role in ("devcontainer", "docker"):
            p = os.path.join(self.fakes, role)
            Path(p).write_text(f'#!{PY} -I\nimport sys\nsys.path.insert(0, "{HERE}")\nimport dr_fake\ndr_fake.main("{role}", "{self.sdir}", __file__)\n')
            os.chmod(p, 0o755)
        self.write_facts()

    def write_facts(self):
        self.facts["endpointFingerprint"] = fingerprint(self.facts["engineId"])
        Path(self.sdir, "facts.json").write_text(json.dumps(self.facts))

    def policy_doc(self, **over) -> dict:
        doc = C.load(C.LC / "fixtures/policy/operator-policy.valid.json")
        doc["principal"] = self.principal
        doc["allowedRoots"] = [self.parent]
        doc["executables"] = {"devcontainer": os.path.join(self.fakes, "devcontainer"), "runtime": os.path.join(self.fakes, "docker")}
        doc["runtimeContexts"][0]["endpointFingerprint"] = fingerprint(ENGINE_ID if not self.facts.get("endpointChanged") else "OTHER:ENGINE")
        if "check_environment" not in doc["operations"]:
            doc["operations"] = sorted(doc["operations"] + ["check_environment"])
        doc.update(over)
        return doc

    @property
    def principal(self) -> str:
        return getpass.getuser() if not self.dropped else self._nobody_name()

    @staticmethod
    def _nobody_name():
        try:
            import pwd
            return pwd.getpwuid(NOBODY).pw_name
        except KeyError:
            return "nobody"

    def write_policy(self, doc=None, mode=0o600):
        Path(self.policy_path).write_text(json.dumps(doc or self.policy_doc(), indent=2))
        os.chmod(self.policy_path, mode)

    def _own(self):
        """When the suite runs as root, the product runs as uid 65534 (setpriv) so that mode-0000 files are unreadable (testSeams)."""
        if os.geteuid() == 0 and shutil.which("setpriv"):
            self.dropped = True
            for dp, dn, fn in os.walk(self.base):
                for n in dn + fn:
                    try:
                        os.lchown(os.path.join(dp, n), NOBODY, NOBODY)
                    except OSError:
                        pass
            os.chown(self.base, NOBODY, NOBODY)
            self.write_policy()
            os.chown(self.policy_path, NOBODY, NOBODY)

    def chown_tree(self, path):
        if self.dropped:
            for dp, dn, fn in os.walk(path):
                for n in dn + fn + [""]:
                    try:
                        os.lchown(os.path.join(dp, n) if n else dp, NOBODY, NOBODY)
                    except OSError:
                        pass

    def cleanup(self):
        for dp, dn, fn in os.walk(self.base):
            try:
                os.chmod(dp, 0o755)
            except OSError:
                pass
        shutil.rmtree(self.base, ignore_errors=True)

    # -- running -----------------------------------------------------------------------------------------------------
    def env(self, **extra) -> dict:
        e = {"PATH": f"{self.fakes}:/usr/local/bin:/usr/bin:/bin", "HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
             "XDG_STATE_HOME": self.state, "XDG_CACHE_HOME": os.path.join(self.home, ".cache"), "LANG": "C.UTF-8", "TMPDIR": self.base}
        if self.seams:
            e["AIBOX_TEST_DR_ROOT"] = self.droot
            e["AIBOX_TEST_DR_NOW"] = OBSERVED_AT
        e.update(self.extra_env)
        e.update(extra)
        return e

    def prefix(self) -> list:
        return ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups"] if self.dropped else []

    def aibox(self, argv, *, env=None, timeout=None, binary=None, stdin=None, cwd=None) -> Res:
        exe = binary or (self.t.aibox_seams if self.seams else self.t.aibox) or self.t.aibox
        return run(self.prefix() + [exe] + list(argv), env=env if env is not None else self.env(), cwd=cwd or self.root,
                   timeout=timeout or self.t.timeout, stdin=stdin)

    def doctor_argv(self, context="local", *, checks=(), online=False, rid="r1", fmt="json", config=None, extra=()) -> list:
        a = ["doctor", "--context", context, "--project", self.root, "--format", fmt, "--log-format", "jsonl", "--request-id", rid]
        if context == "operator":
            a += ["--runtime-context", "fake", "--policy", self.policy_path]
        for c in checks:
            a += ["--check", c]
        if online:
            a.append("--online")
        if config:
            a += ["--config", config]
        return a + list(extra)

    # -- fakes' logs -------------------------------------------------------------------------------------------------
    def _log(self, name):
        p = os.path.join(self.sdir, name)
        if not os.path.exists(p):
            return []
        return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]

    def calls(self): return self._log("calls.log")
    def unexpected(self): return self._log("unexpected.log")
    def children(self):
        """Argument vectors after the launcher, as (role, args)."""
        return [(c["role"], c["argv"][1:]) for c in self.calls()]

    def trees(self, exclude_home=()):
        return {"project": snapshot(self.root), "home": snapshot(self.home, exclude_home), "state": snapshot(self.state), "droot": snapshot(self.droot)}
