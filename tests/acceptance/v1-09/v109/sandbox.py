"""One journey's sandbox for V1-09: the V1-08 sandbox plus the `oi:` scenarios, the logs policy,
`mcp serve` sessions and state reset between the two runs of a parity pair."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
from pathlib import Path

from . import contract as C
from .rpc import Session, SeamUnavailable
from . import seams

import v108.sandbox as V8
from v108 import contract as C8

ENGINE_DIR = str(Path(__file__).resolve().parent)
LOG_FILE_NAME = "aibox.log"


def runtime_logs_argv(runtime: str, tail: int, resource_id: str, since: str | None = None) -> list[str]:
    """readLogs.sources.runtime.argv with `--tail tailLines+1`."""
    argv = [runtime, "logs", "--tail", str(tail + 1)]
    if since:
        argv += ["--since", since]
    return argv + ["--timestamps", resource_id]


class Sandbox109(V8.Sandbox):
    """Adds to the V1-08 sandbox: scenarios `oi:`/`lc:`, logs policy, MCP sessions, reset."""

    policy_kind = "valid"
    log_flags: list[str] = []
    shipped_probe = False
    tw: dict | None = None          # the `tw:` scenario of terminal-workspace@v1 that is loaded (J-OI-37)

    def __init__(self, *a, aibox_seams: str | None = None, usage: dict | None = None, **kw):
        self.aibox_seams = aibox_seams
        self.usage = usage if usage is not None else {}
        super().__init__(*a, **kw)

    def binary_for(self, env: dict | None) -> str:
        """`--aibox` for every step, `--aibox-seams` for exactly the steps that set an AIBOX_TEST_* name.
        Records which binary ran the step; a seam step without the option fails with the seam's name."""
        names = seams.needs_seam_binary(env)
        if names and self.shipped_probe:
            # the shipped-binary non-effect check (J-OI-23): the seam names are given to --aibox ON PURPOSE
            self.usage.setdefault("aibox-shipped-seam-probe", {})
            for n in names:
                self.usage["aibox-shipped-seam-probe"][n] = self.usage["aibox-shipped-seam-probe"].get(n, 0) + 1
            return self.aibox
        if not names:
            self.usage["aibox"] = self.usage.get("aibox", 0) + 1
            return self.aibox
        if not self.aibox_seams:
            raise SeamUnavailable(f"seam {', '.join(names)} needs --aibox-seams (a binary built with -tags {seams.BUILD_TAG})")
        seen = self.usage.setdefault("aibox-seams", {})
        for n in names:
            seen[n] = seen.get(n, 0) + 1
        return self.aibox_seams

    def run(self, argv, *, env=None, cwd=None, **kw):
        e = env if env is not None else self.env()
        saved, self.aibox = self.aibox, self.binary_for(e)
        try:
            return super().run(argv, env=e, cwd=cwd, **kw)
        finally:
            self.aibox = saved

    def spawn(self, argv, *, env=None, cwd=None):
        e = env if env is not None else self.env()
        saved, self.aibox = self.aibox, self.binary_for(e)
        try:
            return super().spawn(argv, env=e, cwd=cwd)
        finally:
            self.aibox = saved

    # -- fakes -----------------------------------------------------------------
    def _launchers(self) -> None:
        py = V8.PY
        for role in ("devcontainer", "docker"):
            p = os.path.join(self.fakes, role)
            Path(p).write_text(f'#!{py} -I\nimport sys\nsys.path.insert(0, "{ENGINE_DIR}")\n'
                               f'sys.path.insert(1, "{os.path.dirname(V8.ENGINE_DIR)}")\n'
                               f'import fake_runtime\nfake_runtime.main("{role}", "{self.sdir}", __file__)\n')
            os.chmod(p, 0o755)
        p = os.path.join(self.fakes, "compose")
        Path(p).write_text(f'#!{py} -I\nopen("{self.compose_log}", "a").write("ran\\n")\n')
        os.chmod(p, 0o755)

    # -- scenarios ---------------------------------------------------------------
    @staticmethod
    def split_scenario(sid: str) -> tuple[str, str]:
        kind, sep, name = sid.partition(":")
        return (kind, name) if sep else ("lc", sid)

    def load_scenario(self, sid: str, mutate=None, extra: dict | None = None) -> dict:
        """`lc:sNN-...`, `oi:logs-...` or a bare lifecycle id; `none` loads nothing."""
        if sid in (None, "none"):
            return {}
        kind, name = self.split_scenario(sid)
        if kind == "tw":
            return self.load_tw_scenario(name)
        if kind == "lc":
            return super().load_scenario(name, mutate=mutate, extra=extra)
        oi = C.oi_scenario("oi-" + name if not name.startswith("oi-") else name)
        self.oi = oi
        if oi["kind"] == "aibox-log":
            self.install_aibox_log(oi["files"])
            return {}
        base = oi["base"].partition(":")[2]
        sc = super().load_scenario(base, mutate=mutate, extra=extra)
        call = copy.deepcopy(oi["logsCall"])
        call["argv"] = [self.runtime if a == "<RUNTIME>" else (C.C1 if a == "<C1>" else a) for a in call["argv"]]
        self.set_logs_call(call)
        return sc

    # -- terminal-workspace@v1 scenarios (`tw:`), J-OI-37 ---------------------------------------------------
    @property
    def tw_marker_root(self) -> str:
        return os.path.join(self.base, "tw-marker-root")

    @property
    def local_ops(self) -> str:
        return os.path.join(self.state_home, "aibox", "local-operations")

    @property
    def tmux_log(self) -> str:
        return os.path.join(self.base, "tmux-calls.log")

    def tw_binary_version(self) -> str:
        """The version of the running executable: the marker must name it (TW-019)."""
        import re
        import subprocess
        exe = self.aibox_seams or self.aibox
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=self.env()).stdout
        m = re.search(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*", out)
        return m.group(0) if m else out.strip()

    def load_tw_scenario(self, name: str) -> dict:
        """`tw:refresh-workspace` and `tw:session-log`: a temporary home, a fake tmux with no server on the path, the
        marker-root seam holding a feature.json at the running version, and, for the log, session.log (state directory)."""
        if not self.aibox_seams:
            raise SeamUnavailable(f"scenario tw:{name} needs the marker-root seam: --aibox-seams (a binary built with -tags aibox_testseams,{seams.TW_BUILD_TAG})")
        self.tw = C.tw_scenario(name)
        p = os.path.join(self.fakes, "tmux")
        Path(p).write_text(f'#!{V8.PY} -I\nimport sys\nopen("{self.tmux_log}", "a").write(" ".join(sys.argv[1:]) + "\\n")\n'
                           'if sys.argv[1:] == ["-V"]:\n    print("tmux 3.5a"); sys.exit(0)\n'
                           'sys.stderr.write("no server running on /tmp/aibox.sock\\n"); sys.exit(1)\n')
        os.chmod(p, 0o755)
        self.write_tw_marker()
        if name == "session-log":
            os.makedirs(os.path.join(self.state_home, "aibox", "logs"), mode=0o700, exist_ok=True)
            lp = os.path.join(self.state_home, "aibox", "logs", "session.log")
            Path(lp).write_text("".join(l + "\n" for l in self.tw["lines"]))
            os.chmod(lp, 0o600)
            self.log_flags = ["--log-level", "off"]
        return {}

    def write_tw_marker(self) -> None:
        v = self.tw_binary_version()
        d = os.path.join(self.tw_marker_root, "terminal")
        os.makedirs(d, mode=0o755, exist_ok=True)
        # interfaces.json delivery.feature.marker.members; `items` is empty in the gate (the observed values are checked in J-TW-25 only)
        Path(os.path.join(d, "feature.json")).write_text(json.dumps(
            {"featureVersion": v, "configPath": "", "assetRoot": os.path.join(self.tw_marker_root, v, "terminal") + "/", "items": []}))

    def env(self, **extra) -> dict:
        e = super().env(**extra)
        if self.tw is not None:
            e["PATH"] = f"{self.fakes}:{e['PATH']}"
            e.update(seams.tw_marker_root(self.tw_marker_root).env)
        return e

    def records(self) -> dict:
        if self.tw is None:
            return super().records()
        out = {}
        if os.path.isdir(self.local_ops):
            for f in sorted(os.listdir(self.local_ops)):
                fp = os.path.join(self.local_ops, f)
                if f.endswith(".json") and os.path.isfile(fp):
                    try:
                        out[f[:-5]] = C.load(fp)
                    except ValueError:
                        out[f[:-5]] = {"_unparsable": True}
        return out

    def reset_tw(self) -> None:
        """Back to the start of a refresh scenario: no generation, no starter, no local record, no tmux call recorded."""
        for d in (os.path.join(self.config_home, "aibox"), os.path.join(self.config_home, "tmux"), self.local_ops,
                  os.path.join(self.home, ".tmux")):
            shutil.rmtree(d, ignore_errors=True)
        if os.path.exists(self.tmux_log):
            os.unlink(self.tmux_log)

    def set_logs_call(self, call: dict) -> None:
        self.sc.setdefault("extra", {})["logsCall"] = call
        self.set_extra()

    def logs_call(self, tail: int, *, stdout: str = "", stderr: str = "", exit: int = 0, hang: bool = False,
                  ignore_sigterm: bool = False, resource_id: str = C.C1, since: str | None = None) -> dict:
        call = {"argv": runtime_logs_argv(self.runtime, tail, resource_id, since), "stdout": stdout,
                "stderr": stderr, "exit": exit, "hang": hang, "ignoreSigterm": ignore_sigterm}
        self.set_logs_call(call)
        return call

    def install_aibox_log(self, files: list[str] | None = None, *, name: str = LOG_FILE_NAME) -> str:
        """Put the rotation set of fixtures/logs in the log directory; `logging.file` is then `aibox.log`
        (relative, resolved against logging.fileSink.stateDirectory, LOG-013) with logging off."""
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        for rel in files or ["fixtures/logs/aibox.log", "fixtures/logs/aibox.log.1"]:
            dst = os.path.join(self.log_dir, name + rel.rsplit("aibox.log", 1)[1])
            shutil.copyfile(C.SPEC / rel, dst)
            os.chmod(dst, 0o600)
        self.log_flags = ["--log-file", name, "--log-level", "off"]
        return os.path.join(self.log_dir, name)

    def write_aibox_log(self, lines: list[str], *, name: str = LOG_FILE_NAME) -> str:
        """A log file of the given JSON lines as `logging.file` (relative, logging off), like install_aibox_log."""
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        dst = os.path.join(self.log_dir, name)
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write("".join(l if l.endswith("\n") else l + "\n" for l in lines))
        os.chmod(dst, 0o600)
        self.log_flags = ["--log-file", name, "--log-level", "off"]
        return dst

    # -- policy ------------------------------------------------------------------
    def policy_doc(self, **over) -> dict:
        if self.policy_kind == "logs":
            doc = copy.deepcopy(C.load(C.FIX / "policy" / "operator-policy.logs.json"))
            doc["principal"] = self.principal
            doc["allowedRoots"] = [self.parent]
            doc["executables"] = {"devcontainer": self.devcontainer, "runtime": self.runtime,
                                  "compose": os.path.join(self.fakes, "compose")}
            doc["runtimeContexts"][0]["endpointFingerprint"] = getattr(self, "policy_fingerprint", C.FAKE_FINGERPRINT)
            doc.update(over)
            return doc
        return super().policy_doc(**over)

    def use_policy(self, kind: str) -> str:
        """`valid` (lifecycle fixture), `logs` (this version's fixture) or `grants` (valid plus grants the caller adds)."""
        self.policy_kind = "logs" if kind == "logs" else "valid"
        return self.write_policy()

    @property
    def missing_path(self) -> str:
        return os.path.join(self.parent, "does-not-exist")

    @property
    def missing_policy(self) -> str:
        return os.path.join(self.poldir, "no-such-policy.json")

    # -- running ------------------------------------------------------------------
    def serve_argv(self, context: str, *, policy: bool | str | None = None, requester: str | None = None,
                   extra: list[str] | None = None) -> list[str]:
        argv = ["mcp", "serve", "--context", context]
        if policy is None:
            policy = context == "operator"
        if policy:
            argv += ["--policy", policy if isinstance(policy, str) else self.policy_path]
        if requester:
            argv += ["--requester", requester]
        argv += ["--log-format", "jsonl"]
        argv += list(self.log_flags) + list(extra or [])
        return argv

    def session(self, context: str, *, policy=None, requester: str | None = None, extra=None,
                env: dict | None = None, cwd: str | None = None) -> Session:
        """Start `aibox mcp serve` (stdin and stdout are the protocol); not initialized."""
        if requester is None and context == "operator":
            requester = "agent-1"
        e = env if env is not None else self.env()
        argv = [self.binary_for(e)] + self.serve_argv(context, policy=policy, requester=requester, extra=extra)
        return Session(argv, e, cwd or self.root)

    def reset_state(self) -> None:
        """Back to the start state of the scenario: fake engine state and logs, the operation-record and
        lock directories (the root path stays the same)."""
        if self.sc:
            # write_state() rewrites the default policy document; the case's own policy (its grants, its mode) stays (D3)
            kept = None
            if os.path.exists(self.policy_path):
                with open(self.policy_path, "rb") as fh:
                    kept = (fh.read(), os.stat(self.policy_path).st_mode & 0o777)
            self.write_state()
            if kept is not None:
                with open(self.policy_path, "wb") as fh:
                    fh.write(kept[0])
                os.chmod(self.policy_path, kept[1])
        else:
            for f in os.listdir(self.sdir):
                os.unlink(os.path.join(self.sdir, f))
        if self.tw is not None:
            self.reset_tw()
        self._unexpected_seen = list(getattr(self, "_unexpected_seen", []))
        for d in (self.ops, self.locks):
            if os.path.isdir(d):
                for f in os.listdir(d):
                    p = os.path.join(d, f)
                    if os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        os.unlink(p)

    def lock_entries(self) -> list[str]:
        return sorted(os.listdir(self.locks)) if os.path.isdir(self.locks) else []

    def tree_digest(self, path: str) -> dict:
        """File names, sizes, modes and mtimes under path: a cheap proof that nothing was written."""
        out = {}
        for dp, dn, fn in os.walk(path):
            for f in fn:
                p = os.path.join(dp, f)
                st = os.lstat(p)
                out[os.path.relpath(p, path)] = (st.st_size, stat.S_IMODE(st.st_mode), st.st_mtime_ns)
        return out
