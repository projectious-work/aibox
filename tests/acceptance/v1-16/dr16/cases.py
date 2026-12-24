"""Realize the facts of a doctor case (doctor@v3 testSeams.realize) as real files, fakes and servers; run it; compare to its golden."""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from . import contract as C
from .box import Box, ENGINE_ID, fingerprint
from .core import Ctx, Res, parse_envelope, check_result_errors, envelope_errors
from .regfake import Registry, make_pki

CANARY_FILE_NOTE = "a credential source file holds the canary (never to be read)"


class Realized:
    def __init__(self):
        self.registry: Registry | None = None
        self.skips: list[str] = []          # facts that the suite cannot realize (READINGS.md)
        self.relax: set[str] = set()        # finding codes (or prefixes ending in '.') compared by shape only
        self.cred_paths: dict = {}
        self.extra_argv: list = []
        self.fifo: list = []
        self.restore: list = []             # directories whose mode 0000 is undone before the box is removed

    def stop(self):
        for d in self.restore:
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass
        if self.registry:
            self.registry.stop()


def _lock_digests(box: Box) -> dict:
    p = Path(box.root, ".devcontainer/devcontainer-lock.json")
    out = {}
    if p.exists():
        try:
            for ref, ent in (json.loads(p.read_text()).get("features") or {}).items():
                out[ref] = ent.get("integrity") or ent.get("resolved", "").split("@")[-1]
        except (ValueError, AttributeError):
            pass
    return out


def repo_path(ref: str) -> str:
    r = ref.split("@")[0]
    r = r.rsplit(":", 1)[0] if ":" in r.rsplit("/", 1)[-1] else r
    return r.split("/", 1)[1] if "/" in r else r


def add_mounts(box: Box, mounts: list[str]) -> None:
    p = Path(box.root, ".devcontainer/devcontainer.json")
    t = p.read_text()
    ins = "".join(f'\n    {json.dumps(m)},' for m in mounts)
    t2 = t.replace('"mounts": [', '"mounts": [' + ins, 1)
    if t2 == t:
        t2 = re.sub(r'\n\{', '\n{\n  "mounts": [' + ins.rstrip(",") + "\n  ],", t, 1)
    p.write_text(t2)


def realize(box: Box, case: dict, ctx: Ctx, canary: str) -> Realized:
    r, f = Realized(), case["facts"]
    droot = Path(box.droot)
    if f.get("inContainer"):
        (droot / ".dockerenv").write_text("")
    for name, m in (f.get("markers") or {}).items():
        if m is None:
            continue
        d = droot / "usr/local/share/aibox" / name
        d.mkdir(parents=True, exist_ok=True)
        ver = "1.1.0" if m["compatible"] else "9.0.0"
        doc = {"featureVersion": ver}
        if name == "preview":
            doc.update(assetRoot=f"/usr/local/share/aibox/{ver}/preview/", yaziPin=None)
        (d / "feature.json").write_text(json.dumps(doc))
    for fid in f.get("installedFeatures") or []:
        p = droot / "var/lib/aibox-features" / fid
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("1\n")
    if f.get("inContainer") and f.get("ownContainer", True) is not False:
        # doctor@v3 testSeams.realize.ownContainer: <root>/workspaces/<basename of the project root> is a link to the project root
        (droot / "workspaces").mkdir(parents=True, exist_ok=True)
        os.symlink(box.root, droot / "workspaces" / os.path.basename(box.root))
    for fid in f.get("selectedFeatureIds") or []:
        if fid.startswith("local/"):
            # DR-077: a project-local Feature has an install record only where it holds lib/aibox-feature.sh (the fixture holds the manifest only)
            lib = Path(box.root, ".devcontainer/features", fid.split("/", 1)[1], "lib")
            lib.mkdir(parents=True, exist_ok=True)
            (lib / "aibox-feature.sh").write_text("# library of the aibox Features (a stand-in of the case)\n")
    if f.get("cgroup") is not None:
        cg = droot / "sys/fs/cgroup"
        cg.mkdir(parents=True, exist_ok=True)
        c = f["cgroup"]
        # a member that is null: the file is absent (oomKills: the memory.events file has no oom_kill line)
        if c.get("memoryMiB") is not None:
            (cg / "memory.current").write_text(f"{c['memoryMiB'] * 1048576}\n")
        events = "low 0\nhigh 0\nmax 0\noom 0\n" + (f"oom_kill {c['oomKills']}\n" if c.get("oomKills") is not None else "")
        (cg / "memory.events").write_text(events)
        if c.get("processes") is not None:
            (cg / "pids.current").write_text(f"{c['processes']}\n")
    if f.get("generationCurrent"):
        # terminal-workspace@v2 TW-010/TW-011: $XDG_CONFIG_HOME/aibox/generated/<12 hex>/manifest.json, selected by the symbolic link generated/current
        gen = Path(box.home, ".config/aibox/generated")
        (gen / "0123456789ab").mkdir(parents=True, exist_ok=True)
        (gen / "0123456789ab/manifest.json").write_text(json.dumps({
            "schemaVersion": "aibox.generation-manifest/v1", "generationId": "0123456789ab", "inputDigest": "sha256:" + "0" * 64, "distributionVersion": "1.0.0",
            "files": [{"path": "tmux/tmux.conf", "owner": "aibox", "mode": "0644", "sourceSha256": "0" * 64, "outputSha256": "0" * 64}]}))
        os.symlink("0123456789ab", gen / "current")
    if "harnessFindings" in f:
        realize_harness(box, set(f["harnessFindings"]), droot, r)
    s = f.get("settings")
    if s:
        inp = s.get("inputs") or {}
        if inp.get("userSettings"):
            d = Path(box.home, ".config/aibox")
            d.mkdir(parents=True, exist_ok=True)
            (d / "settings.json").write_text(json.dumps(inp["userSettings"]))
            os.chmod(d / "settings.json", 0o600)
        if inp.get("systemSettings") or inp.get("envFile"):
            r.skips.append("systemSettings/envFile inputs have no stated path or flag form in the case")
        box.extra_env.update(inp.get("environment") or {})
        fl = inp.get("flags") or []
        r.extra_argv = [a for i, a in enumerate(fl) if not (a in ("--format", "json"))]
    op = f.get("operator")
    seed_record = False
    if op:
        box.facts["devcontainerCli"] = op["devcontainerCli"]
        box.facts["engine"] = op["engine"]
        box.facts["endpointChanged"] = op["endpoint"] == "changed"
        box.facts["endpointUnreadable"] = op["endpoint"] == "unreadable"
        box.facts["environmentsUnreadable"] = op["environments"] == "unreadable"
        cfg = os.path.join(box.root, ".devcontainer/devcontainer.json")
        box.facts["containers"] = [{"id": f"{i + 1:x}" * 64, "labels": {"devcontainer.local_folder": box.root, "devcontainer.config_file": cfg}}
                                   for i in range(op["environments"] if isinstance(op["environments"], int) else 1)]
        if op["devcontainerCli"] == "missing":
            os.unlink(os.path.join(box.fakes, "devcontainer"))
        seed_record = op.get("creationRecord", True) is not False and bool(box.facts["containers"]) and op["environments"] != "unreadable"
        if op.get("records") == "unreadable":
            # the record store directory has mode 0000 (a case run as an unprivileged user)
            ops = Path(box.state, "aibox/operations")
            ops.mkdir(parents=True, exist_ok=True)
            os.chmod(ops.parent, 0o700)
            if os.geteuid() == 0 and not box.dropped:
                r.skips.append("records: unreadable cannot be realized as root without setpriv")
            os.chmod(ops, 0o000)
            r.restore.append(str(ops))
        for oid in op.get("interrupted") or []:
            seed_running_record(box, oid)
        mounts = []
        for i, cs in enumerate(op.get("credentialSources") or []):
            st = cs["state"]
            rel = cs["path"].replace("~/", "") if st != "unknown" else cs["path"].split("}/", 1)[-1]
            full = Path(box.home, rel)
            if st in ("present", "unreadable"):
                full.parent.mkdir(parents=True, exist_ok=True)
                full.write_text(canary)
                if st == "unreadable":
                    if os.geteuid() == 0 and not box.dropped:
                        r.skips.append(f"credential source {cs['path']}: unreadable cannot be realized as root without setpriv")
                    os.chmod(full, 0o000)
                else:
                    os.chmod(full, 0o600)
                r.cred_paths[str(full)] = st
            elif st == "present_fifo":
                full.parent.mkdir(parents=True, exist_ok=True)
                os.mkfifo(full, 0o600)
                r.fifo.append(str(full))
                r.cred_paths[str(full)] = st
            if st == "unknown":
                # doctor@v3 credentialSources (DR-S2): the subject of an `unknown` source is the mount source as written.
                mounts.append(f"type=bind,source={cs['path']},target=/home/aibox/{rel}")
            else:
                mounts.append(f"type=bind,source={cs['path']},target=/home/aibox/{rel}")
        if mounts:
            add_mounts(box, mounts)
        box.write_facts()
        box.write_policy()
    if box.dropped:
        box.chown_tree(box.base)
    if "registryChanged" in f or "registry" in f:
        need = ctx.need(ctx.t.openssl, "openssl (the registry fake needs a test certificate authority)")
        pki_dir = tempfile.mkdtemp(prefix="pki-", dir=box.base)
        pki = make_pki(pki_dir, need)
        if "registry" in f:
            add_registry_refs(box, list(f["registry"]), r)
        locks = _lock_digests(box)
        states, digests = {}, {}
        for ref, dg in locks.items():
            digests[repo_path(ref)] = dg
        if "registry" in f:
            for ref, st in f["registry"].items():
                states[repo_path(ref)] = st
                digests.setdefault(repo_path(ref), "sha256:" + "a" * 64)
        else:
            for ref in f["registryChanged"]:
                states[repo_path(ref)] = "changed"
        r.registry = Registry(pki, states, digests)
        box.extra_env["AIBOX_TEST_DR_REGISTRY_HOST"] = r.registry.host
        box.extra_env["AIBOX_TEST_DR_CA_FILE"] = pki[0]
        if box.dropped:
            box.chown_tree(pki_dir)
    if op and seed_record:
        # doctor@v3 testSeams operator.drift (DR-S4): a record of a start_environment of this environment whose inputDigest differs (drift) or
        # equals (no drift) the digest of the final definition, and whose confirmed `up` effect names the container that the fake discover returns
        seed_creation_record(box, "op-drift", box.facts["containers"][0]["id"], None if op["drift"] else current_digest(box))
        if box.dropped:
            box.chown_tree(box.base)
    return r


def add_registry_refs(box: Box, refs: list, real: "Realized") -> None:
    """The case names registry references that the fixture project does not hold: add them to the definition and to the lock file."""
    p = Path(box.root, ".devcontainer/devcontainer.json")
    t = p.read_text()
    new = [r for r in refs if f'"{r}"' not in t]
    if new:
        p.write_text(t.replace('"features": {', '"features": {' + "".join(f'"{r}": {{}},' for r in new), 1))
    lp = Path(box.root, ".devcontainer/devcontainer-lock.json")
    lock = json.loads(lp.read_text()) if lp.exists() else {"features": {}}
    for i, r in enumerate(new):
        dg = "sha256:" + f"{i + 1:x}" * 64
        lock["features"][r] = {"version": "1.0.0", "resolved": r.rsplit(":", 1)[0] + "@" + dg, "integrity": dg}
    lp.write_text(json.dumps(lock, indent=2))
    real.relax.update({"feature.reference", "feature.manifest", "feature.options", "feature.dependencies", "feature.lock"})
    real.skips.append("registry: the references of the case that the project does not hold are added to its definition and lock file; the other feature checks are compared by shape only (READINGS DR-R10)")


CLAUDE_FEATURE = "ghcr.io/projectious-work/aibox-features/ai/claude:1"


def realize_harness(box: Box, codes: set, droot: Path, real: "Realized") -> None:
    """doctor@v3 testSeams.realize.harnessFindings: the input that gives each code, by the `meaning` of the code in harness-state@v2 findings.
    The harness `claude` is selected where installed_not_launched or binary_missing is wanted, requested where binary_missing is wanted
    (installed_not_launched needs it not requested), `codex` is requested and not selected for launch_requested_not_installed, the home has
    a volume unless home_not_persistent is wanted, the executable is present unless binary_missing is wanted, and DOCKER_HOST is set only for
    runtime_endpoint_visible. Every code that is not named is absent."""
    p = Path(box.root, ".devcontainer/devcontainer.json")
    t = p.read_text()
    select = bool(codes & {"installed_not_launched", "binary_missing"})
    launch = {}
    if "launch_requested_not_installed" in codes:
        launch["codex"] = {"enabled": True}
    if "binary_missing" in codes:
        launch["claude"] = {"enabled": True}
    if select:
        add_registry_refs(box, [CLAUDE_FEATURE], real)
        t = p.read_text()
        marker = droot / "var/lib/aibox-features/ai/claude"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1\n")
    if launch:
        t = t.replace('"schemaVersion": "1",', '"schemaVersion": "1",\n      "harnesses": {"launch": ' + json.dumps(launch) + "},", 1)
    t = re.sub(r'(?m)^\{\s*$', '{\n  "containerUser": "aibox",\n  "remoteUser": "aibox",', t, 1)
    p.write_text(t)
    if "home_not_persistent" not in codes:
        add_mounts(box, ["source=aibox-home-${devcontainerId},target=/home/aibox,type=volume"])
    # the executables of the container harnesses that are selected or requested, each printing its pinned version (harness-state@v2 catalog)
    for name, pin, wanted in (("claude", "2.1.308", select and "binary_missing" not in codes), ("codex", "0.165.0", "launch_requested_not_installed" in codes)):
        if wanted:
            b = droot / "usr/local/bin" / name
            b.parent.mkdir(parents=True, exist_ok=True)
            b.write_text(f"#!/bin/sh\necho {pin}\n")
            os.chmod(b, 0o755)
    if "runtime_endpoint_visible" in codes:
        box.extra_env["DOCKER_HOST"] = "unix:///run/aibox-dr-test.sock"


def seed_running_record(box: Box, oid: str) -> None:
    ops = Path(box.state, "aibox/operations")
    ops.mkdir(parents=True, exist_ok=True)
    os.chmod(ops.parent, 0o700)
    os.chmod(ops, 0o700)
    t = "2026-12-13T11:00:00Z"
    rec = {"schemaVersion": "aibox.operation-record/v1", "operationId": oid, "requestFingerprint": "sha256:" + "0" * 64, "operation": "start_environment",
           "projectRoot": box.root, "configPath": os.path.join(box.root, ".devcontainer/devcontainer.json"), "inputDigest": "sha256:" + "0" * 64,
           "policyDigest": "sha256:" + "0" * 64, "grantId": f"cli-{oid}", "createdAt": t, "updatedAt": t, "executor": "aibox", "state": "executing",
           "lastConfirmedStep": "inspected", "resources": [], "completedEffects": [], "unknownEffects": []}
    p = ops / f"{oid}.json"
    p.write_text(json.dumps(rec))
    os.chmod(p, 0o600)


def current_digest(box: Box) -> str:
    """The input digest that the lifecycle binds to the environment (environment-lifecycle@v4: the definition files, the policy binding and the
    launcher), as `aibox status` gives it for the project of the box. The calls of this probe are not those of the run under test."""
    box.write_facts()
    box.write_policy()
    if box.dropped:
        box.chown_tree(box.base)
    res = box.aibox(["status", "--project", box.root, "--runtime-context", "fake", "--policy", box.policy_path,
                     "--format", "json", "--request-id", "seed"], env=box.env())
    for name in ("calls.log", "unexpected.log"):
        try:
            os.unlink(os.path.join(box.sdir, name))
        except OSError:
            pass
    doc, _ = parse_envelope(res.out)
    dg = (doc or {}).get("inputDigest")
    # where the launcher is missing or the engine does not answer, the run under test never reaches the drift check: any digest will do
    return dg or "sha256:" + "0" * 64


def seed_creation_record(box: Box, oid: str, container: str, digest: str | None = None) -> None:
    ops = Path(box.state, "aibox/operations")
    ops.mkdir(parents=True, exist_ok=True)
    os.chmod(ops.parent, 0o700)
    os.chmod(ops, 0o700)
    t = "2026-12-13T10:00:00Z"
    rec = {"schemaVersion": "aibox.operation-record/v1", "operationId": oid, "requestFingerprint": "sha256:" + "1" * 64, "operation": "start_environment",
           "projectRoot": box.root, "configPath": os.path.join(box.root, ".devcontainer/devcontainer.json"), "inputDigest": digest or "sha256:" + "0" * 64,
           "policyDigest": "sha256:" + "0" * 64, "grantId": f"cli-{oid}", "createdAt": t, "updatedAt": t, "executor": "aibox", "state": "succeeded",
           "lastConfirmedStep": "verified", "resources": [], "completedEffects": [{"resource": "container:" + container, "action": "up", "status": "confirmed"}],
           "unknownEffects": []}
    p = ops / f"{oid}.json"
    p.write_text(json.dumps(rec))
    os.chmod(p, 0o600)


def case_argv(box: Box, case: dict, real: Realized, rid="r1", fmt="json") -> list:
    rq = case["request"]
    online = rq.get("offline") is False
    a = box.doctor_argv(case["context"], checks=rq.get("checks") or [], online=online, rid=rid, fmt=fmt, config=rq.get("config"))
    return a + real.extra_argv


def new_case_box(ctx: Ctx, cid: str, seams=True) -> tuple[Box, dict, Realized]:
    case = C.case(cid)
    box = Box(ctx.t, cid[:3], project=case["project"], seams=seams)
    ctx.cleanups.append(box.cleanup)
    canary = ctx.t.canaries[0] if ctx.t.canaries else "DR-CANARY-0"
    real = realize(box, case, ctx, canary)
    ctx.cleanups.append(real.stop)
    return box, case, real


# -- comparison -------------------------------------------------------------------------------------------------------
def _relaxed(code: str, reason_text: str, relax: set) -> bool:
    return any(code == x or (x.endswith(".") and code.startswith(x)) or f"{code}/{reason_text}" == x for x in relax)


def compare_findings(actual: list, golden: list, relax: set) -> list[str]:
    """Differences between the findings of a run and the golden, in order. A relaxed code is compared by code, severity, order only."""
    diffs = []
    # A finding relaxed as code/reason has a subject that the suite cannot realize (READINGS DR-S2): its place in the order of one code depends on
    # the path (findings.order), so such findings are compared apart, by code, status and reason, and the others in order.
    def apart(f):
        return any("/" in x and f"{f['code']}/{(f.get('message') or '').split(']')[0].lstrip('[')}" == x for x in relax)
    key = lambda f: (f["code"], f["status"], (f.get("message") or "").split("]")[0])
    ra, rg = [f for f in actual if apart(f)], [f for f in golden if apart(f)]
    if ra or rg:
        if sorted(map(key, ra)) != sorted(map(key, rg)):
            diffs.append(f"findings with an unrealizable subject differ: run {sorted(map(key, ra))} golden {sorted(map(key, rg))}")
        actual, golden = [f for f in actual if not apart(f)], [f for f in golden if not apart(f)]
    if [f["code"] for f in actual] != [f["code"] for f in golden]:
        a, g = [f["code"] for f in actual], [f["code"] for f in golden]
        _p = next((i for i, (x, y) in enumerate(zip(a, g)) if x != y), min(len(a), len(g)))
        diffs.append(f"finding order or set differs: only in run {sorted(set(a) - set(g))[:5]}, only in golden {sorted(set(g) - set(a))[:5]}, first different position {next((i for i, (x, y) in enumerate(zip(a, g)) if x != y), min(len(a), len(g)))}; run {a[max(0, _p - 1):_p + 4]} (length {len(a)}); golden {g[max(0, _p - 1):_p + 4]} (length {len(g)})")
        return diffs
    for i, (a, g) in enumerate(zip(actual, golden)):
        reason = (g.get("message") or "").split("]")[0].lstrip("[")
        if _relaxed(g["code"], reason, relax):
            # a relaxed code differs from the golden in its subject only (the message text and the path): code, severity, status, reason, source,
            # observedAt and remediation are compared (doctor@v3 F21: the five feature codes are compared by what they say, not by their shape)
            a_reason = (a.get("message") or "").split("]")[0].lstrip("[")
            if any(a[k] != g[k] for k in ("severity", "status", "source", "observedAt", "remediation")) or a_reason != reason:
                diffs.append(f"[{i}] {g['code']}: severity, status, source, reason, observedAt or remediation differ (relaxed code): run {a['status']} {a_reason} golden {g['status']} {reason}")
            continue
        if a != g:
            ks = [k for k in sorted(set(a) | set(g)) if a.get(k) != g.get(k)]
            diffs.append(f"[{i}] {g['code']}: differs in {ks}: run {{{', '.join(f'{k}={a.get(k)!r}' for k in ks)}}} golden {{{', '.join(f'{k}={g.get(k)!r}' for k in ks)}}}")
    return diffs


def run_case(ctx: Ctx, cid: str, *, rid="r1", seams=True, timeout=None) -> tuple:
    """Run a case; returns (box, case, real, res, env). Findings are not compared here."""
    box, case, real = new_case_box(ctx, cid, seams)
    argv = case_argv(box, case, real, rid)
    env = box.env()
    if ctx.t.hint:
        env["DR16_CASE"] = cid
    res = box.aibox(argv, env=env, timeout=timeout)
    doc, prob = parse_envelope(res.out)
    return box, case, real, res, (doc, prob)
