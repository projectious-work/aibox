"""A sandbox project (the generated fixture project of a case, a state directory, a home) and the way the suite runs
`aibox migrate ...` against it. Every sandbox lives in its own temporary directory; request identifiers, the engine
endpoint of the test seam and every path are unique per sandbox, so parallel runs cannot collide."""

from __future__ import annotations

import json
import re
import os
import secrets
import shutil
import stat
from pathlib import Path

from . import model as M
from .core import Result, T, run

SHIMS = ("docker", "podman", "nerdctl", "devcontainer", "docker-compose", "curl", "wget", "git")
CLOCK = "2026-12-20T12:00:00Z"
SEVERITY_CLASS = {"error": "blocker", "warning": "acknowledge", "info": "info"}
ERR_EXIT = {"succeeded": 0, "no_change": 0}


class Out:
    """One finished `aibox migrate` call and what it printed."""

    def __init__(self, res: Result):
        self.res = res
        self.env = None
        try:
            doc = json.loads(res.out) if res.out.strip() else None
            self.env = doc if isinstance(doc, dict) else None
        except ValueError:
            self.env = None

    @property
    def exit(self):
        return self.res.exit

    @property
    def crashed(self) -> bool:
        """The process died without an envelope (a signal, or nothing valid on stdout)."""
        return self.res.signal is not None or self.env is None

    @property
    def outcome(self):
        return (self.env or {}).get("outcome")

    @property
    def error(self) -> dict:
        return (self.env or {}).get("error") or {}

    @property
    def code(self):
        return self.error.get("code")

    @property
    def data(self):
        return (self.env or {}).get("data")

    @property
    def conflicts(self) -> list:
        return (self.data or {}).get("conflicts") or []

    @property
    def codes(self) -> set:
        return {c.get("code") for c in self.conflicts}

    def codes_of(self, klass: str) -> set:
        return {c.get("code") for c in self.conflicts if SEVERITY_CLASS.get(c.get("severity")) == klass}

    @property
    def blockers(self) -> set:
        return self.codes_of("blocker")

    @property
    def digest(self):
        return (self.env or {}).get("inputDigest")

    @property
    def planid(self):
        return (self.data or {}).get("planId")

    @property
    def manifest(self):
        return (self.data or {}).get("manifest")

    @property
    def activated(self):
        return (self.data or {}).get("activated")

    @property
    def evidence(self) -> list:
        return (self.env or {}).get("evidence") or []

    def evidence_with(self, prefix: str) -> list:
        return [e for e in self.evidence if e.startswith(prefix)]

    @property
    def acknowledges(self) -> list:
        for e in self.evidence:
            if e.startswith("acknowledges"):
                return [x for x in e[len("acknowledges"):].strip().split(",") if x]
        return []

    @property
    def outputs(self) -> dict:
        """{path: action} from the `output <action> <path> <digest>` evidence lines (golden results/preview-succeeded.json)."""
        out = {}
        for e in self.evidence:
            parts = e.split(" ")
            if parts[0] == "output" and len(parts) >= 4:
                out[" ".join(parts[2:-1])] = parts[1]
        return out

    def summary(self) -> str:
        return "outcome=%s exit=%s code=%s" % (self.outcome, self.exit, self.code)


class Box:
    def __init__(self, t: T, name: str, files: dict, facts: dict = None, decisions=None, case_id: str = ""):
        self.t, self.name, self.case_id = t, name, case_id
        self.files, self.facts = files, dict(facts or {})
        self.decisions = decisions
        self.base = t.tmp(name)
        self.project = self.base / "project"
        self.state_root = self.base / "state"
        self.home = self.base / "home"
        self.shims = self.base / "shims"
        self.shim_log = self.base / "shim.log"
        self.decisions_path = self.base / "decisions.json"
        self.endpoint = "sha256:" + secrets.token_hex(32)
        self.rid = "mg20-%s-%s" % (t.jid.lower(), secrets.token_hex(4))
        self._n = 0
        self.last_op = None
        self.mutations: dict = {}  # request id -> (operation, outcome, error code) of every apply and rollback
        self.last = None
        self.planid = None
        self.digest = None
        self.init()

    # ------------------------------------------------------------ the project
    def init(self) -> None:
        for d in (self.project, self.state_root, self.home, self.shims):
            shutil.rmtree(d, ignore_errors=True)
        for d in (self.state_root, self.home, self.shims):
            d.mkdir(parents=True, mode=0o755)
        for name in SHIMS:
            p = self.shims / name
            p.write_text('#!/bin/sh\necho "%s $*" >> "$MG20_SHIM_LOG"\nexit 97\n' % name)
            p.chmod(0o755)
        self.shim_log.write_text("")
        self.write_project()
        if self.decisions is not None:
            self.decisions_path.write_text(self.decisions if isinstance(self.decisions, str) else json.dumps(self.decisions))

    def write_project(self) -> None:
        """The checker's rule: fixed modes (a checkout's modes depend on the umask), then the facts that only real files carry."""
        root = self.project
        for rel, text in self.files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.t.c.cases_module().materialize_extras(root, self.facts)
        modes = self.facts.get("modes", {})
        for p in [root, *root.rglob("*")]:
            if p.is_dir():
                os.chmod(p, 0o755)
            elif p.relative_to(root).as_posix() not in modes:
                os.chmod(p, 0o644)

    def reset(self) -> None:
        """The same sandbox, the same paths, a fresh project (so that two runs hash to the same plan)."""
        self.init()
        self.last = None

    def write(self, rel: str, text: str, mode: int = None) -> Path:
        p = self.project / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        if mode is not None:
            p.chmod(mode)
        return p

    def read(self, rel: str) -> str:
        return (self.project / rel).read_text()

    # ------------------------------------------------------------ the process
    def env(self, mg: bool = False, seams: dict = None) -> dict:
        env = {"PATH": "%s:/usr/bin:/bin" % self.shims, "HOME": str(self.home), "LANG": "C", "TZ": "UTC",
               "XDG_STATE_HOME": str(self.state_root), "TMPDIR": str(self.base), "MG20_SHIM_LOG": str(self.shim_log)}
        if mg:
            env["AIBOX_TEST_STATE_ROOT"] = str(self.state_root)
            env["AIBOX_TEST_ENDPOINT"] = self.endpoint
            env["AIBOX_TEST_CLOCK"] = CLOCK
        for k, v in (seams or {}).items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = str(v)
        return env

    def fact_seams(self) -> dict:
        """The facts of a case that only a test seam can inject (MG-141): kinds, owners, sizes, unreadable files."""
        s = {}
        f = self.facts
        if f.get("kinds"):
            s["AIBOX_TEST_KINDS"] = ",".join("%s=%s" % kv for kv in f["kinds"].items())
        if f.get("owners"):
            foreign = os.geteuid() + 1
            s["AIBOX_TEST_OWNERS"] = ",".join("%s=%d" % (k, foreign) for k in f["owners"])
        if f.get("sizes"):
            s["AIBOX_TEST_SIZES"] = ",".join("%s=%d" % kv for kv in f["sizes"].items())
        if f.get("unreadable"):
            s["AIBOX_TEST_UNREADABLE"] = ",".join(f["unreadable"])
        return s

    def binary(self, mg: bool) -> str:
        b = self.t.tools.mgtest if mg else self.t.tools.aibox
        return str(b)

    def next_id(self) -> str:
        self._n += 1
        return "%s-%d" % (self.rid, self._n)

    def call(self, op: str, flags: list, mg: bool = False, seams: dict = None, request: str = None, decisions: bool = True,
             timeout: float = 120, project=None) -> Out:
        argv = [self.binary(mg), "migrate", op, "--project", str(project or self.project), "--format", "json",
                "--request-id", request or self.next_id()] + list(flags)
        if decisions and self.decisions is not None and op in ("preview", "apply"):
            argv += ["--decisions", str(self.decisions_path)]
        res = run(argv, self.env(mg, seams), cwd=self.base, timeout=timeout)
        out = Out(res)
        self.last = out
        self.last_op = op
        if op in ("apply", "rollback"):
            self.mutations[argv[argv.index("--request-id") + 1]] = (op, None if out.crashed else out.outcome, out.code)
        return out

    def preview(self, mg: bool = None, seams: dict = None, request: str = None, decisions: bool = True) -> Out:
        fs = self.fact_seams()
        mg = bool(fs) if mg is None else mg
        out = self.call("preview", [], mg=mg, seams={**fs, **(seams or {})}, request=request, decisions=decisions)
        if out.planid:
            self.planid, self.digest = out.planid, out.digest
        return out

    def apply(self, digest: str = None, planid: str = None, seams: dict = None, request: str = None, decisions: bool = True,
              facts: bool = True) -> Out:
        fs = self.fact_seams() if facts else {}
        return self.call("apply", ["--plan-id", planid or self.planid or "mg-" + "0" * 20, "--digest", digest or self.digest or "sha256:" + "0" * 64, "--yes"],
                         mg=True, seams={**fs, **(seams or {})}, request=request, decisions=decisions)

    def rollback(self, digest: str = None, planid: str = None, seams: dict = None, request: str = None, project=None) -> Out:
        flags = ["--plan-id", planid or self.planid or "mg-" + "0" * 20, "--digest", digest or self.digest or "sha256:" + "0" * 64, "--yes"]
        return self.call("rollback", flags, mg=True, seams=seams, request=request, project=project)

    def raw(self, argv: list, mg: bool = False, seams: dict = None, timeout: float = 60) -> Out:
        """An arbitrary command line (usage errors): `aibox <argv...>` with the sandbox environment."""
        res = run([self.binary(mg)] + list(argv), self.env(mg, seams), cwd=self.base, timeout=timeout)
        self.last = Out(res)
        self.last_op = None
        return self.last

    def apply_ok(self, **kw) -> Out:
        """Preview with the normal binary (or the seam binary when facts need it), then apply with the digest."""
        pv = self.preview()
        return self.apply(**kw) if pv.digest else pv

    # ------------------------------------------------------------ observation
    @property
    def migrations(self) -> Path:
        return self.state_root / "aibox" / "migrations"

    def plan_dir(self, planid: str = None) -> Path:
        return self.migrations / (planid or self.planid or "")

    def journal(self, planid: str = None):
        p = self.plan_dir(planid) / "journal.jsonl"
        return M.parse_journal(p.read_bytes() if p.is_file() else b"")

    def manifest_doc(self, planid: str = None):
        p = self.plan_dir(planid) / "manifest.json"
        return json.loads(p.read_text()) if p.is_file() else None

    def project_tree(self, skip=(), dirs: bool = True) -> dict:
        return M.tree(self.project, skip, dirs)

    def project_files(self) -> dict:
        return M.files_tree(self.project)

    def state_tree(self) -> dict:
        return M.tree(self.state_root)

    def home_tree(self) -> dict:
        return M.tree(self.home)

    def everything(self) -> dict:
        return {"project": self.project_tree(), "state": self.state_tree(), "home": self.home_tree()}

    def _bookkeeping(self, rel: str, desc: str) -> bool:
        """True for a new entry of the state directory that operation-core@v1 makes for an apply or a rollback (AM-21): the private
        directories, an empty lock file, and the operation record of exactly a request of this box whose state is its outcome."""
        if rel in ("aibox", "aibox/locks", "aibox/operations"):
            return desc == "dir 700"
        if re.fullmatch(r"aibox/locks/[0-9a-f]{64}\.lock", rel):
            return desc == "file 600 " + M.sha256_hex(b"")
        m = re.fullmatch(r"aibox/operations/([^/]+)\.json", rel)
        if not m or m[1] not in self.mutations or not desc.startswith("file 600 "):
            return False
        op, outcome, code = self.mutations[m[1]]
        if code in ("busy", "dependency_missing"):  # ends before the lock: no record
            return False
        try:
            rec = json.loads((self.state_root / rel).read_text())
        except (OSError, ValueError):
            return False
        return (rec.get("operationId") == m[1] and rec.get("operation") == "migrate_" + op
                and (outcome is None or rec.get("state") == outcome))

    def changes(self, before: dict) -> dict:
        """{part: differences} since the snapshot of everything(). After an apply or a rollback the bookkeeping of operation-core@v1
        (MG-082 lock, MG-113 record) is no change where it is new and well formed; after a preview nothing is excused (MG-003)."""
        now = self.everything()
        if self.last_op in ("apply", "rollback"):
            early = self.last.code in ("busy", "dependency_missing")
            now["state"] = {k: v for k, v in now["state"].items() if k in before["state"] or (early and v.startswith("file ")) or not self._bookkeeping(k, v)}
        return {part: d for part in now if (d := M.diff_trees(before[part], now[part]))}

    def unchanged(self, before: dict) -> bool:
        return not self.changes(before)

    def shim_calls(self) -> list:
        try:
            return [x for x in self.shim_log.read_text().splitlines() if x]
        except OSError:
            return []

    def norm(self, obj):
        """Replace the real paths by the symbols of the goldens."""
        return M.subst(M.subst(obj, str(self.state_root), "/STATE"), str(self.project), "/ROOT")


def case_box(t: T, cid: str, name: str = None) -> Box:
    """The sandbox of a case of fixtures/cases.json, generated by the checker's own case module (MG-143)."""
    C = t.c.cases_module()
    case = C.CASES[cid]
    return Box(t, name or cid, C.PROJECTS[cid], case.get("facts"), case.get("decisions"), cid)


def mode_of(p: Path) -> int:
    return stat.S_IMODE(os.lstat(p).st_mode)
