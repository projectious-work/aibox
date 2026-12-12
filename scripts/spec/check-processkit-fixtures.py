#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Validate (and with `goldens` regenerate) the fixtures of processkit-integration@v1 offline (J-PK-01).

Usage: check-processkit-fixtures.py [check|goldens]

check: compile every schema; rebuild the archives and compare bytes and digests;
re-run the reference model (processkit_reference.py) over the stage, inspect,
apply, verify and entries cases and compare with the committed goldens; validate
every golden and every fixtures/invalid file against its schema.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import processkit_reference as R
from processkit_reference import FIX, REPO, SPEC, Refusal, pretty, sha

HS = REPO / "spec/harness-state/v2/schemas"
schemas = {p.name.split(".")[0]: json.loads(p.read_text()) for p in sorted((SPEC / "schemas").glob("*.schema.json"))}
ext = [json.loads((HS / n).read_text()) for n in ("managed-entries.schema.json", "merge-result.schema.json")]
registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in [*schemas.values(), *ext])
validators = {n: Draft202012Validator(s, registry=registry, format_checker=FormatChecker()) for n, s in schemas.items()}
problems = []
count = {"valid": 0, "invalid": 0}


def validate(name, doc, label, valid=True):
    errors = list(validators[name].iter_errors(doc))
    if bool(errors) == valid:
        problems.append(f"{label}: {'schema ' + name + ' rejects it' if valid else 'schema ' + name + ' accepts an invalid document'} {[e.message for e in errors][:2]}")
    count["valid" if valid else "invalid"] += 1


def arc(rel):
    return (FIX / "archives" / rel).read_bytes()


SEL = {"packages": ["minimal"], "include": [], "exclude": [], "serving": None, "servingArgs": []}
FULL = {**SEL, "packages": ["full"]}
SRC2 = "https://fork.example.test/pkfix/pkfix"
D = json.loads((FIX / "archives/DIGESTS.json").read_text()) if (FIX / "archives/DIGESTS.json").exists() else {}


def digest(name):
    return D[name]["sha256"]


# ---------------------------------------------------------------- case builders
def inspect_cases():
    ok = {"source": R.SOURCE, "version": "1.0.0", "archive": "pkfix-1.0.0.tar", "archiveSha256": digest("pkfix-1.0.0.tar")}
    url = {"source": R.SOURCE, "version": "1.0.0", "archiveUrl": "https://example.test/pkfix/releases/pkfix-1.0.0.tar", "archiveSha256": digest("pkfix-1.0.0.tar")}
    k = R.FEATURE_KEY
    def d(opts, extra=None):
        f = {"ghcr.io/projectious-work/aibox-features/ai/claude:1": {}, **(extra or {})}
        if opts is not None:
            f[k] = opts
        return {"name": "pk-demo", "build": {"dockerfile": "Dockerfile"}, "features": f}
    return [
        ("harness-only", d(None)),
        ("minimal-vendored", d(ok)),
        ("minimal-url", d(url)),
        ("with-selection", d({**ok, "packages": "minimal,full", "include": "beta", "exclude": "gamma", "serving": "aggregate"})),
        ("default-source", d({k2: v for k2, v in ok.items() if k2 != "source"})),
        ("version-latest", d({**ok, "version": "latest"})),
        ("version-unset", d({**ok, "version": "unset"})),
        ("version-branch", d({**ok, "version": "main"})),
        ("missing-digest", d({k2: v for k2, v in ok.items() if k2 != "archiveSha256"})),
        ("uppercase-digest", d({**ok, "archiveSha256": digest("pkfix-1.0.0.tar").upper()})),
        ("source-credentials", d({**ok, "source": "https://user:secret@example.test/pkfix/pkfix"})),
        ("source-ssh", d({**ok, "source": "git@example.test:pkfix/pkfix.git"})),
        ("url-http", d({**url, "archiveUrl": "http://example.test/pkfix/pkfix-1.0.0.tar"})),
        ("url-and-archive", d({**url, "archive": "pkfix-1.0.0.tar"})),
        ("neither-url-nor-archive", d({k2: v for k2, v in ok.items() if k2 != "archive"})),
        ("archive-path-escape", d({**ok, "archive": "../pkfix-1.0.0.tar"})),
        ("package-bad-name", d({**ok, "packages": "Minimal"})),
        ("serving-bad", d({**ok, "serving": "Agg Regate"})),
        ("local-feature", {"name": "pk-demo", "build": {"dockerfile": "Dockerfile"}, "features": {"./features/process/processkit": ok}}),
        ("empty-version", d({**ok, "version": ""})),
        ("serving-args", d({**ok, "serving": "aggregate", "servingArgs": "--port=8765,--lazy"})),
        ("serving-args-bad", d({**ok, "servingArgs": "a b"})),
        ("duplicate-feature", d(ok, {"ghcr.io/projectious-work/aibox-features/process/processkit:1.0": ok})),
    ]


def stage_cases():
    base, want = "pkfix-1.0.0.tar", digest("pkfix-1.0.0.tar")
    rows = [("valid", base, "1.0.0", want), ("wrong-digest", base, "1.0.0", "0" * 64),
            ("version-mismatch", base, "1.0.1", want), ("fork-valid", "pkfix-fork-1.0.0.tar", "1.0.0", digest("pkfix-fork-1.0.0.tar")),
            ("setuid-cleared", "pkfix-setuid-1.0.0.tar", "1.0.0", digest("pkfix-setuid-1.0.0.tar")),
            ("legacy-no-interface", "legacy-0.28.8.tar", "0.28.8", digest("legacy-0.28.8.tar"))]
    for u in ("traversal", "absolute", "backslash", "symlink", "symlink-escape", "hardlink", "duplicate", "no-manifest", "manifest-invalid",
              "payload-file-missing", "file-digest-mismatch", "unlisted-file", "installer-directory", "installer-symlink"):
        rows.append((f"unsafe-{u}", f"unsafe/{u}.tar", "1.0.0", digest(f"unsafe/{u}.tar")))
    rows.append(("tampered-after-pin", base, "1.0.0", digest("unsafe/file-digest-mismatch.tar")))
    out = []
    for cid, a, v, w in rows:
        try:
            pin = R.stage(arc(a), v, w)
            out.append({"id": cid, "archive": a, "version": v, "archiveSha256": w, "exit": 0, "refusal": None, "pin": pin})
        except Refusal as e:
            out.append({"id": cid, "archive": a, "version": v, "archiveSha256": w, "exit": e.exit_code,
                        "refusal": R.refusal("stage", e.code, e.exit_code), "pin": None})
    return out


def tree(project):
    return sorted(str(p.relative_to(project)) for p in project.rglob("*") if p.is_file())


EXIT = {"same_version_repin": 5, "source_change": 5, "downgrade": 5, "installer_contract_violation": 4}


def run_step(project, step):
    if step["op"] == "edit":
        p = project / step["path"]; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(step["content"]); return None
    if step["op"] == "delete":
        (project / step["path"]).unlink(); return None
    if step["op"] == "symlink":
        target = project.parent / "elsewhere"; target.mkdir(exist_ok=True)
        (project / step["path"]).symlink_to("../elsewhere"); return None
    a = step["archive"]
    out = {"op": "apply", "archive": a, "version": step["version"], "selection": step["selection"],
           "source": step.get("source", R.SOURCE), "dryRun": step.get("dryRun", False),
           "acceptRepin": step.get("acceptRepin", False), "overwrite": step.get("overwrite", [])}
    if "archiveSha256" in step:
        out["archiveSha256"] = step["archiveSha256"]
    if "path" in step:
        out["path"] = step["path"]
    try:
        res, lock = R.apply(project, arc(a), step["version"], step.get("archiveSha256", digest(a)), step["selection"],
                            source=out["source"], dry_run=out["dryRun"], accept_repin=out["acceptRepin"], overwrite=out["overwrite"],
                            path_env=step.get("path"))
        out["exit"] = EXIT.get(res["reason"], 0) if res["status"] == "blocked" else 0
        out["result"], out["refusal"] = res, None
        lp = project / ".devcontainer/processkit.lock.json"
        out["lockAfter"] = json.loads(lp.read_text()) if lp.exists() else None
    except Refusal as e:
        out.update(exit=e.exit_code, refusal=R.refusal("apply", e.code, e.exit_code), result=None, lockAfter=None)
    out["treeAfter"] = tree(project)
    return out


def scenarios():
    s = []
    def sc(i, desc, steps):
        s.append({"id": i, "description": desc, "projectName": "pk-demo", "steps": steps})
    ap = lambda a, v, sel=SEL, **kw: {"op": "apply", "archive": a, "version": v, "selection": {"servingArgs": [], **sel}, **kw}
    ed = lambda p, c: {"op": "edit", "path": p, "content": c}
    A1, A2, AF, AM, AL, AN = "pkfix-1.0.0.tar", "pkfix-1.1.0.tar", "pkfix-fork-1.0.0.tar", "pkfix-misbehave-1.0.0.tar", "legacy-0.28.8.tar", "pkfix-noscript-1.0.0.tar"
    sc("fresh-and-idempotent", "fresh install, then the same run again", [ap(A1, "1.0.0"), ap(A1, "1.0.0")])
    sc("dry-run-writes-nothing", "plan then apply", [ap(A1, "1.0.0", dryRun=True), ap(A1, "1.0.0")])
    sc("agents-md-user-owned", "an existing AGENTS.md is never replaced", [ed("AGENTS.md", "# mine\n"), ap(A1, "1.0.0")])
    sc("adopt-existing-files", "files equal to the plan are adopted, a different file is kept (the v0 conversion case)",
       [ed("context/INDEX.md", "# Index (pkfix 1.0.0)\n"), ed("context/schemas/item.yaml", "kind: mine\n"), ap(A1, "1.0.0")])
    sc("default-packages", "an empty packages selection means the manifest defaultPackages", [ap(A1, "1.0.0", {**SEL, "packages": []})])
    sc("user-deleted-file-stays-deleted", "a deleted processkit file is kept deleted and recreated only by --overwrite",
       [ap(A1, "1.0.0"), {"op": "delete", "path": "context/skills/alpha/SKILL.md"}, ap(A1, "1.0.0"), ap(A1, "1.0.0"),
        ap(A1, "1.0.0", overwrite=["context/skills/alpha/SKILL.md"])])
    sc("unknown-names", "a package or skill name that the manifest does not list is refused",
       [ap(A1, "1.0.0", {**SEL, "packages": ["nosuch"]}), ap(A1, "1.0.0", {**SEL, "include": ["nosuch"]})])
    sc("installer-runtime-missing", "a command required by the manifest is absent", [ap(A1, "1.0.0", path="/nonexistent")])
    sc("overwrite-refused", "--overwrite of a create-only file or an unplanned path is refused",
       [ap(A1, "1.0.0"), ap(A1, "1.0.0", overwrite=["AGENTS.md"]), ap(A1, "1.0.0", overwrite=["context/none.md"])])
    sc("installer-edits-user-file", "an installer that changes a user file outside the plan is blocked",
       [ed("context/notes.md", "my notes\n"), ap("pkfix-misedit-1.0.0.tar", "1.0.0")])
    sc("installer-deletes-user-file", "an installer that deletes a user file is blocked",
       [ed("context/notes.md", "my notes\n"), ap("pkfix-misdelete-1.0.0.tar", "1.0.0")])
    sc("installer-wrong-mode", "an installer that writes another mode than the plan is blocked", [ap("pkfix-mismode-1.0.0.tar", "1.0.0")])
    sc("plan-agents-not-create-only", "a plan that does not mark AGENTS.md create-only is blocked", [ap("pkfix-agentsflag-1.0.0.tar", "1.0.0")])
    sc("installer-ignores-exclude", "a plan that lists an excluded skill is blocked", [ap("pkfix-ignoreexclude-1.0.0.tar", "1.0.0", {**FULL, "exclude": ["beta"]})])
    sc("project-path-symlink", "a plan path below a symbolic link is blocked", [{"op": "symlink", "path": "context"}, ap(A1, "1.0.0")])
    sc("exclude-wins", "exclude removes a skill that a package lists", [ap(A1, "1.0.0", {**FULL, "exclude": ["beta"]})])
    sc("required-skill-excluded", "excluding a required skill is refused", [ap(A1, "1.0.0", {**SEL, "exclude": ["alpha"]})])
    sc("user-edit-survives-upgrade", "upgrade keeps an edited file, updates unedited ones, keeps files removed upstream",
       [ap(A1, "1.0.0", FULL), ed("context/skills/alpha/SKILL.md", "# alpha (mine)\n"), ed("context/skills/mine/SKILL.md", "# my own skill\n"), ap(A2, "1.1.0", FULL)])
    sc("overwrite-named-file", "an explicit --overwrite replaces exactly that edited file",
       [ap(A1, "1.0.0"), ed("context/skills/alpha/SKILL.md", "# alpha (mine)\n"), ap(A2, "1.1.0", overwrite=["context/skills/alpha/SKILL.md"])])
    sc("same-version-repin", "the same version with another digest is blocked, then accepted",
       [ap(A1, "1.0.0"), ap(AF, "1.0.0"), ap(AF, "1.0.0", acceptRepin=True)])
    sc("source-change", "another source with the same version is blocked, then accepted",
       [ap(A1, "1.0.0"), ap(AF, "1.0.0", source=SRC2), ap(AF, "1.0.0", source=SRC2, acceptRepin=True)])
    sc("downgrade", "a lower version is blocked", [ap(A2, "1.1.0"), ap(A1, "1.0.0")])
    sc("installer-writes-outside-plan", "a file written outside the plan blocks the run and writes no lock", [ap(AM, "1.0.0")])
    sc("entry-script-missing", "an entry whose script is not in the install is dropped and reported", [ap(AN, "1.0.0", FULL)])
    sc("legacy-no-interface", "a release without integration.json is a blocking result", [ap(AL, "0.28.8")])
    sc("tampered-archive", "an archive whose digest differs from the pin is refused before extraction",
       [ap(A1, "1.0.0", archiveSha256=digest("unsafe/file-digest-mismatch.tar"))])
    out = []
    for item in s:
        project = Path(tempfile.mkdtemp()) / item["projectName"]
        project.mkdir(parents=True)
        item["steps"] = [{**st, **(run_step(project, st) or {})} for st in item["steps"]]
        shutil.rmtree(project.parent, ignore_errors=True)
        out.append(item)
    return out


def entries_cases():
    import io, tarfile
    out = []
    for cid, a, sel, serving, sargs in (("granular-minimal", "pkfix-1.0.0.tar", ["alpha", "skill-gate"], None, []),
                                         ("granular-full", "pkfix-1.0.0.tar", ["alpha", "beta", "skill-gate"], None, []),
                                         ("aggregate", "pkfix-1.0.0.tar", ["alpha", "skill-gate"], "aggregate", []),
                                         ("aggregate-serving-args", "pkfix-1.0.0.tar", ["alpha", "skill-gate"], "aggregate", ["--port=8765", "--lazy"]),
                                         ("serving-args-ignored-by-granular", "pkfix-1.0.0.tar", ["alpha", "skill-gate"], None, ["--port=8765"]),
                                         ("no-hook-skill", "pkfix-1.0.0.tar", ["alpha"], None, []),
                                         ("serving-unknown", "pkfix-1.0.0.tar", ["alpha"], "daemon", []),
                                         ("required-excluded", "pkfix-1.0.0.tar", ["beta"], None, [])):
        man = json.loads(tarfile.open(fileobj=io.BytesIO(arc(a))).extractfile("integration.json").read())
        try:
            out.append({"id": cid, "archive": a, "skills": sel, "serving": serving, "servingArgs": sargs, "exit": 0, "refusal": None,
                        "document": R.entries_document(man, sel, serving, sargs)})
        except Refusal as e:
            out.append({"id": cid, "archive": a, "skills": sel, "serving": serving, "servingArgs": sargs, "exit": e.exit_code,
                        "refusal": R.refusal("entries", e.code, e.exit_code), "document": None})
    return out


def verify_cases():
    out = []
    pin = R.stage(arc("pkfix-1.0.0.tar"), "1.0.0", digest("pkfix-1.0.0.tar"))
    pin2 = R.stage(arc("pkfix-1.1.0.tar"), "1.1.0", digest("pkfix-1.1.0.tar"))
    ok = json.loads(json.dumps({"features": {R.FEATURE_KEY: {"source": R.SOURCE, "version": "1.0.0", "archive": "pkfix-1.0.0.tar", "archiveSha256": digest("pkfix-1.0.0.tar")}}}))
    def case(cid, definition, pinv, setup, payload_ok=True):
        project = Path(tempfile.mkdtemp()) / "pk-demo"; project.mkdir(parents=True)
        setup(project)
        state = R.inspect_state(json.dumps(definition))
        out.append({"id": cid, "definition": definition, "pin": pinv, "setup": setup.__doc__, "payloadIntact": payload_ok, "expected": R.verify(project, pinv, state, payload_ok)})
        shutil.rmtree(project.parent, ignore_errors=True)
    fresh = lambda p: R.apply(p, arc("pkfix-1.0.0.tar"), "1.0.0", digest("pkfix-1.0.0.tar"), SEL)
    def s_healthy(p):
        "apply pkfix-1.0.0 minimal"; fresh(p)
    def s_modified(p):
        "apply pkfix-1.0.0 minimal; edit context/skills/alpha/SKILL.md"; fresh(p); (p / "context/skills/alpha/SKILL.md").write_text("edited\n")
    def s_missing(p):
        "apply pkfix-1.0.0 minimal; delete context/INDEX.md"; fresh(p); (p / "context/INDEX.md").unlink()
    def s_none(p):
        "no apply"
    def s_invalid(p):
        "apply pkfix-1.0.0 minimal; truncate the lock to {"; fresh(p); (p / ".devcontainer/processkit.lock.json").write_text("{")
    def s_deleted(p):
        "apply pkfix-1.0.0 minimal; delete context/skills/alpha/SKILL.md; apply again"
        fresh(p); (p / "context/skills/alpha/SKILL.md").unlink()
        R.apply(p, arc("pkfix-1.0.0.tar"), "1.0.0", digest("pkfix-1.0.0.tar"), SEL)
    case("healthy", ok, pin, s_healthy)
    case("file-deleted-by-user", ok, pin, s_deleted)
    case("payload-tampered", ok, pin, s_healthy, payload_ok=False)
    case("files-modified", ok, pin, s_modified)
    case("files-missing", ok, pin, s_missing)
    case("not-applied", ok, pin, s_none)
    case("lock-invalid", ok, pin, s_invalid)
    case("not-staged", ok, None, s_none)
    case("not-opted-in", {"features": {}}, None, s_none)
    case("pin-mismatch", ok, pin2, s_healthy)
    ok2 = json.loads(json.dumps(ok)); o = ok2["features"][R.FEATURE_KEY]; o.update(version="1.1.0", archiveSha256=digest("pkfix-1.1.0.tar"), archive="pkfix-1.1.0.tar")
    case("lock-pin-differs", ok2, pin2, s_healthy)
    return out


def inspect_golden():
    return [{"id": i, "definition": d, "expected": R.inspect_state(json.dumps(d))} for i, d in inspect_cases()]


def write(rel, doc):
    p = FIX / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(pretty(doc))


def static_docs():
    stage_ok = json.loads((FIX / "stage/cases.json").read_text())[0]["pin"]
    lock = json.loads((FIX / "apply/scenarios.json").read_text())[0]["steps"][0]["lockAfter"]
    plan = {"schemaVersion": "processkit.install-plan/v1", "skills": ["alpha"], "files": [
        {"path": "AGENTS.md", "sha256": "1" * 64, "mode": "0644", "createOnly": True},
        {"path": "context/skills/alpha/SKILL.md", "sha256": "2" * 64, "mode": "0644", "createOnly": False}]}
    req = {"schemaVersion": "processkit.installer-request/v1", "archiveRoot": "/usr/local/share/aibox/processkit/root", "projectRoot": "/workspaces/pk-demo",
           "packages": ["minimal"], "include": [], "exclude": [], "variables": {"PROJECT_NAME": "pk-demo", "PROCESSKIT_SOURCE": R.SOURCE, "PROCESSKIT_VERSION": "1.0.0"}}
    ev = {"schemaVersion": "aibox.processkit-host-evidence/v1",
          "run": {"commit": "a" * 40, "target": "linux/amd64+docker", "engineKind": "docker", "devcontainerCliVersion": "0.89.0", "engineVersion": "27.3.1"},
          "journeys": [{"id": "J-PK-12", "passed": True, "checks": [{"id": "archive_digest_enforced", "passed": True},
                                                                   {"id": "apply_idempotent", "passed": True, "count": 0},
                                                                   {"id": "real_release_interface_recorded", "passed": True, "recordOnly": True}]}],
          "recorder": {"calls": 12, "forbiddenCalls": 0}}
    valid = {"valid/pin.example.json": stage_ok, "valid/lock.example.json": lock, "valid/installer-plan.example.json": plan,
             "valid/installer-request.example.json": req, "valid/host-evidence.example.json": ev}
    def mod(doc, f):
        d = json.loads(json.dumps(doc)); f(d); return d
    invalid = {
        "invalid/pin.floating-version.json": mod(stage_ok, lambda d: d.update(version="latest")),
        "invalid/pin.digest-short.json": mod(stage_ok, lambda d: d.update(archiveSha256="abc")),
        "invalid/lock.timestamp-member.json": mod(lock, lambda d: d.update(installedAt="2026-12-12T00:00:00Z")),
        "invalid/lock.digest-uppercase.json": mod(lock, lambda d: d["files"][0].update(sha256="A" * 64)),
        "invalid/lock.path-traversal.json": mod(lock, lambda d: d["files"][0].update(path="../outside")),
        "invalid/installer-plan.path-traversal.json": mod(plan, lambda d: d["files"][0].update(path="context/../../x")),
        "invalid/installer-plan.mode-777.json": mod(plan, lambda d: d["files"][0].update(mode="0777")),
        "invalid/installer-request.extra-variable.json": mod(req, lambda d: d["variables"].update(HOSTNAME="x")),
        "invalid/apply-result.unknown-action.json": mod(json.loads((FIX / "apply/scenarios.json").read_text())[0]["steps"][0]["result"], lambda d: d["files"][0].update(action="deleted")),
        "invalid/apply-result.credential-source.json": mod(json.loads((FIX / "apply/scenarios.json").read_text())[0]["steps"][0]["result"], lambda d: d["pin"].update(source="https://u:p@example.test/x/y")),
        "invalid/processkit-state.optedout-with-config.json": {"schemaVersion": "aibox.processkit-state/v1", "optedIn": False, "status": "configured",
            "configured": {"source": None, "version": None, "archiveSha256": None, "archiveSource": None, "packages": [], "include": [], "exclude": [], "serving": None}, "findings": []},
        "invalid/processkit-state.value-echo.json": {"schemaVersion": "aibox.processkit-state/v1", "optedIn": True, "status": "invalid", "configured": {"source": None, "version": None, "archiveSha256": None,
            "archiveSource": None, "packages": [], "include": [], "exclude": [], "serving": None}, "findings": [{"code": "processkit_source_invalid", "severity": "error", "option": "source", "value": "https://u:p@x/y"}]},
        "invalid/verify-result.unknown-status.json": {"schemaVersion": "aibox.processkit-verify/v1", "status": "ok", "findings": [], "files": {"match": 0, "modified": 0, "missing": 0}},
        "invalid/integration-manifest.installer-traversal.json": mod(json.loads((FIX / "source/pkfix-1.0.0/integration.json").read_text()), lambda d: d["installer"].update(path="../install.py")),
        "invalid/integration-manifest.hook-cursor.json": mod(json.loads((FIX / "source/pkfix-1.0.0/integration.json").read_text()), lambda d: d["hooks"][0].update(harnesses=["cursor"])),
        "invalid/integration-manifest.no-interface-version.json": mod(json.loads((FIX / "source/pkfix-1.0.0/integration.json").read_text()), lambda d: d["installer"].update(interface="processkit.installer/v2")),
        "invalid/host-evidence.extra-path-member.json": mod(ev, lambda d: d["run"].update(hostPath="/home/someone")),
        "invalid/host-evidence.unknown-check.json": mod(ev, lambda d: d["journeys"][0]["checks"][0].update(id="anything_else")),
    }
    return valid, invalid


def write_index():
    valid, invalid = static_docs()
    for rel, doc in {**valid, **invalid}.items():
        write(rel, doc)
    files = sorted(str(p.relative_to(FIX)) for p in FIX.rglob("*") if p.is_file() and p.name != "INDEX.json")
    write("INDEX.json", {"description": "Inventory of the fixtures of processkit-integration@v1; validated by J-PK-01 (scripts/spec/check-processkit-fixtures.py).",
                         "valid": sorted(valid), "invalid": sorted(invalid), "files": files})


def goldens():
    global D
    R.build()
    D = json.loads((FIX / "archives/DIGESTS.json").read_text())
    write("inspect/cases.json", inspect_golden())
    write("stage/cases.json", stage_cases())
    write("apply/scenarios.json", scenarios())
    write("entries/cases.json", entries_cases())
    write("verify/cases.json", verify_cases())
    write_index()


def check():
    # fixtures reproduce
    built = R.build_archives()
    for rel, data in built.items():
        have = arc(rel)
        if have != data:
            problems.append(f"archives/{rel}: differs from the rebuilt archive")
        if D.get(rel, {}).get("sha256") != sha(data):
            problems.append(f"archives/DIGESTS.json: {rel} digest differs")
    for name in R.SOURCES:
        for p, (b, mode) in R.source_tree(name).items():
            f = FIX / "source" / name / p
            if not f.is_file() or f.read_bytes() != b or (f.stat().st_mode & 0o777) != mode:
                problems.append(f"source/{name}/{p}: differs")
    for rel in [f"{n}.tar" for n in R.SOURCES if n != "legacy-0.28.8"]:
        import io, tarfile
        man = json.loads(tarfile.open(fileobj=io.BytesIO(arc(rel))).extractfile("integration.json").read())
        validate("integration-manifest", man, rel)
    # goldens reproduce
    for rel, doc in (("inspect/cases.json", inspect_golden()), ("stage/cases.json", stage_cases()), ("apply/scenarios.json", scenarios()),
                     ("entries/cases.json", entries_cases()), ("verify/cases.json", verify_cases())):
        if json.loads((FIX / rel).read_text()) != json.loads(json.dumps(doc)):
            problems.append(f"{rel}: differs from the reference model")
    valid, invalid = static_docs()
    for rel, doc in {**valid, **invalid}.items():
        if json.loads((FIX / rel).read_text()) != doc:
            problems.append(f"{rel}: differs from the generated document")
    # schema validation of goldens
    for c in json.loads((FIX / "inspect/cases.json").read_text()):
        validate("processkit-state", c["expected"], f"inspect/{c['id']}")
    for c in json.loads((FIX / "stage/cases.json").read_text()):
        if c["pin"]:
            validate("pin", c["pin"], f"stage/{c['id']}")
        if c["refusal"]:
            validate("refusal", c["refusal"], f"stage/{c['id']}.refusal")
    for c in json.loads((FIX / "entries/cases.json").read_text()):
        if c["refusal"]:
            validate("refusal", c["refusal"], f"entries/{c['id']}.refusal")
    for sc in json.loads((FIX / "apply/scenarios.json").read_text()):
        for i, st in enumerate(sc["steps"]):
            if st.get("result"):
                validate("apply-result", st["result"], f"apply/{sc['id']}#{i}")
            if st.get("refusal"):
                validate("refusal", st["refusal"], f"apply/{sc['id']}#{i}.refusal")
            if st.get("lockAfter"):
                validate("lock", st["lockAfter"], f"apply/{sc['id']}#{i}.lock")
            doc = (st.get("result") or {}).get("entries") or {}
            if doc.get("document"):
                validate("apply-result", st["result"], f"apply/{sc['id']}#{i}")
    for c in json.loads((FIX / "verify/cases.json").read_text()):
        validate("verify-result", c["expected"], f"verify/{c['id']}")
    for c in json.loads((FIX / "entries/cases.json").read_text()):
        if c["document"]:
            errs = list(Draft202012Validator(ext[0]).iter_errors(c["document"]))
            if errs:
                problems.append(f"entries/{c['id']}: {errs[0].message}")
    # invalid fixtures: <schema>.<name>.json must be rejected by <schema>
    index = json.loads((FIX / "INDEX.json").read_text())
    for rel in index["invalid"]:
        name = Path(rel).name.split(".")[0]
        validate(name, json.loads((FIX / rel).read_text()), rel, valid=False)
    for rel in index["valid"]:
        name = Path(rel).name.split(".")[0]
        validate(name, json.loads((FIX / rel).read_text()), rel)
    # index covers every file
    listed = set(index["files"])
    on_disk = {str(p.relative_to(FIX)) for p in FIX.rglob("*") if p.is_file() and p.name != "INDEX.json"}
    for extra in sorted(on_disk - listed):
        problems.append(f"INDEX.json: file not listed: {extra}")
    for gone in sorted(listed - on_disk):
        problems.append(f"INDEX.json: listed file missing: {gone}")
    # requirements and journeys cite each other
    import re
    req = (SPEC / "requirements.md").read_text()
    jr = (SPEC / "journeys.md").read_text()
    rows = [(m.group(1), m.group(2)) for m in re.finditer(r"^\| (PK-\d+) \|.*\| ([^|]*) \|$", req, re.M)]
    order = [r[0] for r in rows]
    if len(set(order)) != len(order):
        problems.append("requirements.md: duplicate requirement id")
    cited = {}
    for rid, cell in rows:
        js = re.findall(r"J-PK-\d+", cell)
        if not js and not cell.startswith("C"):
            problems.append(f"requirements.md: {rid} cites no journey")
        for j in js:
            cited.setdefault(j, set()).add(rid)
    jrows = {m.group(1): m for m in re.finditer(r"^\| (J-PK-\d+) \| (Offline|Host) \| ([^|]*) \|", jr, re.M)}
    for j in cited:
        if j not in jrows:
            problems.append(f"requirements.md: cites unknown journey {j}")
    for j, m in jrows.items():
        ids = set()
        parts = [x.strip() for x in m.group(3).split(",")]
        for part in parts:
            r2 = re.match(r"(PK-\d+) to (PK-\d+)", part)
            if r2:
                a, b = order.index(r2.group(1)), order.index(r2.group(2))
                ids.update(order[a:b + 1])
            else:
                ids.add(part)
        if ids != cited.get(j, set()):
            problems.append(f"journeys.md: {j} covers {sorted(ids ^ cited.get(j, set()))} differently from requirements.md")
    for name in re.findall(r"schemas/([a-z-]+)\.schema\.json", req + jr + json.dumps(json.loads((SPEC / "interfaces.json").read_text()))):
        if not (SPEC / "schemas" / f"{name}.schema.json").exists() and name not in ("managed-entries", "merge-result", "harness-state"):
            problems.append(f"unknown schema referenced: {name}")
    # interface catalog: v0 mapping covers every processkit-related configuration row of the ledger
    iface = json.loads((SPEC / "interfaces.json").read_text())
    ledger = json.loads((REPO / "ledger/v0-parity/configuration.json").read_text())
    cov = iface["v0MappingCoverage"]["covered_by_prefix"]
    cfgs = {c for r in iface["v0Mapping"] for c in r.get("cfg", [])}
    scope = ("CFG:processkit.", "CFG:context.", "CFG:process.", "CFG:skills.", "CFG:agents.", "CFG:ai.agents.", "CFG:mcp.gateway.",
             "CFG:ai.mcp.gateway.", "CFG:local.mcp.gateway.", "CFG:container.resource_thresholds.processkit")
    for row in ledger:
        i = j = row["id"]
        if i.startswith(scope):
            for pfx, canon in cov.items():
                if j.startswith(pfx):
                    j = canon + j[len(pfx):]
            if j not in cfgs:
                problems.append(f"interfaces.json v0Mapping: ledger row {i} is not covered")
    for r in iface["v0Mapping"]:
        if r["disposition"] not in ("preserved", "changed", "dropped") or not r["why"]:
            problems.append(f"interfaces.json v0Mapping: bad row {r['v0']}")
    for p in sorted(SPEC.glob("schemas/*.json")):
        Draft202012Validator.check_schema(json.loads(p.read_text()))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "goldens":
        goldens()
        print("goldens written")
    else:
        check()
        print(f"processkit fixtures: {count['valid']} valid, {count['invalid']} invalid documents checked")
        if problems:
            print("\n".join(problems))
            sys.exit(1)
