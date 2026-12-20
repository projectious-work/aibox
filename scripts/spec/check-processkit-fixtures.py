#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Validate (and with `goldens` regenerate) the fixtures of processkit-integration@v1 offline (J-PK-01 to J-PK-05).

Usage: check-processkit-fixtures.py [check|goldens]

The merge goldens come from the frozen reference model of harness-state@v2
(harness_state_reference.py), used with the third-party owner `pkfix`. Nothing
here needs Docker, a network or the Go binary.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import harness_state_reference as H
from spec_paths import PROCESSKIT_INTEGRATION as SPEC, REPO

FIX = SPEC / "fixtures"
HS = REPO / "docs/specs/harness-state/v2/schemas"
OWN = {p.name.split(".")[0]: json.loads(p.read_text()) for p in sorted((SPEC / "schemas").glob("*.schema.json"))}
MANAGED = json.loads((HS / "managed-entries.schema.json").read_text())
registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in [*OWN.values(), MANAGED])
problems = []
count = {"valid": 0, "invalid": 0}
PK = FIX / "project/.devcontainer/pkfix"
HARNESSES = ["claude", "codex"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def pretty(v):
    return json.dumps(v, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def validate(schema, doc, label, valid=True):
    errors = list(Draft202012Validator(schema, registry=registry, format_checker=FormatChecker()).iter_errors(doc))
    if bool(errors) == valid:
        problems.append(f"{label}: schema {'rejects a valid' if valid else 'accepts an invalid'} document {[e.message for e in errors][:2]}")
    count["valid" if valid else "invalid"] += 1


# ---------------------------------------------------------------- merge driver (harness-state@v2 reference model)
MCP_FILE = {"claude": ".mcp.json", "codex": ".codex/config.toml"}
HOOK_FILE = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json"}


def merge_run(files, source, harnesses, kind="all", dry_run=False):
    """files: path -> text. Returns (new files, per-file results) like `aibox-harness merge` for the model's targets."""
    files = dict(files)
    rows = []
    for harness in harnesses:
        for k, table, fn in (("mcp", MCP_FILE, H.merge_mcp), ("hooks", HOOK_FILE, H.merge_hooks)):
            if kind not in ("all", k):
                continue
            if harness not in table:
                rows.append({"harness": harness, "kind": k, "path": "none", "action": "unsupported", "reason": "no_native_target", "entries": []})
                continue
            path = table[harness]
            before = files.get(path)
            try:
                text, res = fn(harness, before, source)
            except H.Refuse as e:
                rows.append({"harness": harness, "kind": k, "path": path, "action": "refused", "reason": e.reason, "entries": []})
                continue
            changed = text != before and any(a in ("added", "updated", "removed") for _, a, _ in res)
            action = ("created" if before is None else "updated") if changed else "unchanged"
            if changed and not dry_run:
                files[path] = text
            rows.append({"harness": harness, "kind": k, "path": path, "action": action, "reason": None,
                         "entries": [{"name": n, "action": a, "reason": r} for n, a, r in res]})
    return files, rows


def tree_digest(files):
    return {p: sha(t.encode()) for p, t in sorted(files.items())}


def project_files():
    """The user's starting files: personal entries, a personal permissions member, content files of the product."""
    alpha = {"command": "/usr/bin/personal-alpha"}
    gamma = {"command": "/usr/bin/aibox-gamma"}
    gamma_marked = dict(gamma, _aibox_managed=H.marker("aibox", "pkfix-gamma", gamma))
    return {
        ".mcp.json": H.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}, "pkfix-alpha": alpha, "pkfix-gamma": gamma_marked}}),
        ".claude/settings.json": H.dumps({"permissions": {"allow": ["Bash(ls)"]},
                                          "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "/usr/bin/personal-hook"}]}]}}),
        ".codex/config.toml": "# my codex settings\nmodel = \"personal\"\n\n[mcp_servers.mine]\ncommand = \"/usr/bin/mine\"\n",
        ".cursor/mcp.json": H.dumps({"mcpServers": {"mine": {"command": "/usr/bin/mine"}}}),
        "AGENTS.md": (FIX / "project/AGENTS.md").read_text(),
        "context/NOTES.md": (FIX / "project/context/NOTES.md").read_text(),
    }


def source_doc(name="managed-entries.json"):
    return json.loads((PK / name).read_text())


def edit_beta(files):
    files = dict(files)
    doc = json.loads(files[".mcp.json"])
    doc["mcpServers"]["pkfix-beta"]["args"] = ["--stdio", "--edited-by-user"]
    files[".mcp.json"] = H.dumps(doc)
    return files


def merge_cases():
    full, empty = source_doc(), source_doc("empty-entries.json")
    out = []

    def scenario(cid, note, steps, harnesses=HARNESSES):
        files = project_files()
        start = tree_digest(files)
        res_steps = []
        for st in steps:
            if st == "edit-beta":
                files = edit_beta(files); res_steps.append({"op": "edit", "path": ".mcp.json", "note": "the user edits pkfix-beta"}); continue
            source = full if st in ("register", "register-again", "status") else empty
            files, rows = merge_run(files, source, harnesses, "all", dry_run=(st == "status"))
            res_steps.append({"op": st if st != "register-again" else "register", "source": "managed-entries.json" if source is full else "empty-entries.json",
                              "harnesses": harnesses, "files": rows, "treeAfter": tree_digest(files)})
        out.append({"id": cid, "note": note, "treeBefore": start, "steps": res_steps})

    scenario("register-and-rerun", "pkfix-beta and the hook are added; the personal pkfix-alpha (same name, no marker) is skipped name_collision; the aibox-owned pkfix-gamma is skipped foreign_owner; the second run changes nothing",
             ["register", "register"])
    scenario("edited-entry-kept", "an entry that the user edited after registration is kept user_edited on the next run",
             ["register", "edit-beta", "register"])
    scenario("detach-keeps-personal", "an empty source of owner pkfix removes the unedited pkfix entries and the hook; personal entries, the permissions member, the aibox-owned entry and the content files stay",
             ["register", "detach"])
    scenario("detach-keeps-edited", "detach keeps an edited entry (user_edited) and removes the others",
             ["register", "edit-beta", "detach"])
    scenario("unselected-harness-untouched", "the merge targets only the included harnesses: with claude and opencode included no .codex file is created or changed, and opencode (no native target) is reported unsupported",
             ["register", "detach"], ["claude", "opencode"])
    scenario("status-writes-nothing", "a dry run reports what register would do and writes nothing", ["status"])
    return out


# ---------------------------------------------------------------- script calls (stub aibox-harness)
STUB = "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$STUB_OUT\"\nexit \"${STUB_EXIT:-0}\"\n"


def run_script(mode, args=(), helper=True, stub_exit=0, runs=1):
    tmp = Path(tempfile.mkdtemp())
    try:
        home, proj, bindir = tmp / "home", tmp / "project", tmp / "bin"
        for d in (home, proj, bindir):
            d.mkdir()
        for n in ("managed-entries.json", "empty-entries.json", "pkfix-merge.sh"):
            shutil.copy(PK / n, home / n)
        if helper:
            (bindir / "aibox-harness").write_text(STUB)
            (bindir / "aibox-harness").chmod(0o755)
        env = {"PATH": f"{bindir}:/usr/bin:/bin", "PKFIX_HOME": str(home), "STUB_OUT": str(tmp / "argv"), "STUB_EXIT": str(stub_exit)}
        results = []
        for _ in range(runs):
            if (tmp / "argv").exists():
                (tmp / "argv").unlink()
            p = subprocess.run(["/bin/sh", str(home / "pkfix-merge.sh"), mode, *args], cwd=proj, env=env, capture_output=True, text=True, timeout=30)
            argv = None
            if (tmp / "argv").exists():
                argv = [a.replace(str(proj), "<project>").replace(str(home), "<pkfix-home>") for a in (tmp / "argv").read_text().splitlines()]
            results.append({"exit": p.returncode, "argv": argv, "stderr": p.stderr.replace(str(home), "<pkfix-home>").strip()})
        out = dict(results[0])
        if runs > 1:
            out["sameResultEveryRun"] = all(r == results[0] for r in results)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def call_cases():
    rows = [("register", {"mode": "register"}), ("postcreate", {"mode": "postcreate"}), ("status", {"mode": "status"}), ("detach", {"mode": "detach"}),
            ("register-twice", {"mode": "register", "runs": 2}),
            ("project-flag", {"mode": "register", "args": ["--project", "/work/space"]}),
            ("helper-absent", {"mode": "postcreate", "helper": False}),
            ("merge-refused-register", {"mode": "register", "stub_exit": 3}),
            ("merge-refused-on-create", {"mode": "postcreate", "stub_exit": 3}),
            ("merge-refused-detach", {"mode": "detach", "stub_exit": 3}),
            ("bad-mode", {"mode": "reset"})]
    out = []
    for cid, kw in rows:
        kw = dict(kw)
        mode = kw.pop("mode")
        out.append({"id": cid, "mode": mode, **{k: v for k, v in kw.items()}, **run_script(mode, **kw)})
    return out


# ---------------------------------------------------------------- inspect equality (harnessState)
def load_jsonc(path):
    text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("//"))
    return json.loads(text)


def inspect_cases():
    out = []
    for cid, rel in (("with-content-feature", "project"), ("harness-only", "project-harness-only")):
        doc = load_jsonc(FIX / rel / ".devcontainer/devcontainer.json")
        st = H.state(doc)
        out.append({"id": cid, "definition": f"{rel}/.devcontainer/devcontainer.json", "harnessState": st,
                    "dataMembersAdded": []})
    return out


# ---------------------------------------------------------------- goldens
def write(rel, value):
    p = FIX / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(pretty(value))


def goldens():
    write("merge/cases.json", merge_cases())
    write("calls/cases.json", call_cases())
    write("inspect/cases.json", inspect_cases())
    print("goldens written")


# ---------------------------------------------------------------- checks
def read(rel):
    return json.loads((FIX / rel).read_text())


def check_goldens():
    for rel, fn in (("merge/cases.json", merge_cases), ("calls/cases.json", call_cases), ("inspect/cases.json", inspect_cases)):
        if read(rel) != json.loads(pretty(fn())):
            problems.append(f"fixtures/{rel}: differs from the output of the reference model; run `goldens` and review")
    for c in read("merge/cases.json"):
        validate(OWN["merge-case"], c, f"merge/{c['id']}")
    # every file of every golden step is untouched outside the native files
    for c in read("merge/cases.json"):
        for st in c["steps"]:
            if st["op"] == "edit":
                continue
            for p in ("AGENTS.md", "context/NOTES.md", ".cursor/mcp.json"):
                if st["treeAfter"][p] != c["treeBefore"][p]:
                    problems.append(f"merge/{c['id']}: {p} changed")
            if "codex" not in st["harnesses"] and (".codex/hooks.json" in st["treeAfter"] or st["treeAfter"][".codex/config.toml"] != c["treeBefore"][".codex/config.toml"]):
                problems.append(f"merge/{c['id']}: a codex file was written for an unselected harness")
            if any(r["path"].startswith(".cursor") for r in st["files"]):
                problems.append(f"merge/{c['id']}: a cursor file was targeted")
    ins = {c["id"]: c for c in read("inspect/cases.json")}
    if ins["with-content-feature"]["harnessState"] != ins["harness-only"]["harnessState"]:
        problems.append("inspect: a content Feature changed data.harnessState")


def check_documents():
    idx = read("INDEX.json")
    for rel in idx["valid"]:
        validate(MANAGED, json.loads((FIX / rel).read_text()), rel)
    for rel in idx["invalid"]:
        validate(MANAGED, json.loads((FIX / rel).read_text()), rel, valid=False)
    listed = {p for k in ("valid", "invalid") for p in idx[k]}
    on_disk = {str(p.relative_to(FIX)) for d in ("valid", "invalid") for p in (FIX / d).glob("*.json")}
    if listed != on_disk:
        problems.append(f"INDEX.json differs from the files of valid/ and invalid/: {sorted(listed ^ on_disk)}")
    for name in ("managed-entries.json", "empty-entries.json"):
        validate(MANAGED, source_doc(name), f"pkfix/{name}")
        if source_doc(name)["owner"] != "pkfix":
            problems.append(f"pkfix/{name}: owner is not pkfix")


def contract_problems(doc):
    """Contract rules CF-1 and CF-3 on a managed-entries document (beyond the frozen schema)."""
    out = []
    if doc.get("owner") in ("aibox", "migration", "processkit"):
        out.append("owner is reserved")
    for kind in ("mcpServers", "hooks"):
        for e in doc.get(kind, []):
            h = e.get("harnesses")
            if not h:
                out.append(f"{kind} {e.get('name')}: no harnesses member")
            elif "cursor" in h:
                out.append(f"{kind} {e.get('name')}: names cursor")
    return out


def check_feature():
    meta = json.loads((PK / "devcontainer-feature.json").read_text())
    if meta.get("id") != "pkfix" or not re.match(r"^[0-9]+\.[0-9]+\.[0-9]+$", meta.get("version", "")):
        problems.append("pkfix feature: id or version")
    if "ghcr.io/projectious-work/aibox-features/workspace/runtime" not in meta.get("installsAfter", []):
        problems.append("pkfix feature: installsAfter lacks workspace/runtime (CF-2)")
    if meta.get("postCreateCommand") != "/usr/local/share/pkfix/pkfix-merge.sh postcreate":
        problems.append("pkfix feature: postCreateCommand is not the postcreate call (CF-2)")
    if "options" in meta:
        problems.append("pkfix feature: declares options (the fixture has none)")
    for forbidden in ("mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "containerEnv", "onCreateCommand", "postStartCommand"):
        if forbidden in meta:
            problems.append(f"pkfix feature: declares {forbidden} (CF-11)")
    install = (PK / "install.sh").read_text()
    if "aibox-harness" in install:
        problems.append("pkfix install.sh calls aibox-harness (CF-2: the project is not mounted at build time)")
    merge_sh = (PK / "pkfix-merge.sh").read_text()
    code = "\n".join(l for l in merge_sh.splitlines() if not l.strip().startswith("#"))
    if len(re.findall(r"^\s*aibox-harness merge", code, re.M)) != 1:
        problems.append("pkfix-merge.sh: must call aibox-harness merge exactly once (CF-2)")
    if "--harness" in code:
        problems.append("pkfix-merge.sh: passes --harness (CF-5: the merge targets the included harnesses)")
    for needle in ("--source", "--project", "--kind all", "command -v aibox-harness"):
        if needle not in code:
            problems.append(f"pkfix-merge.sh: missing {needle}")
    for p in (".mcp.json", ".claude/", ".codex/", ".gemini/", ".cursor/", ".continue/", ".pi/", "AGENTS.md", "context/", "aibox.lock", "devcontainer-lock.json", "devcontainer.json"):
        if p in code or p in install:
            problems.append(f"pkfix scripts name {p} (CF-6)")
    for n in ("install.sh", "pkfix-merge.sh"):
        if not os.access(PK / n, os.X_OK):
            problems.append(f"pkfix/{n}: not executable")
    for name in ("managed-entries.json", "empty-entries.json"):
        for pr in contract_problems(source_doc(name)):
            problems.append(f"pkfix/{name}: {pr}")
    samples = {"entry-without-harnesses": {"owner": "pkfix", "mcpServers": [{"name": "x", "command": "/bin/x"}]},
               "hook-names-cursor": {"owner": "pkfix", "hooks": [{"name": "h", "event": "PreToolUse", "command": "/bin/h", "harnesses": ["claude", "cursor"]}]},
               "reserved-owner": {"owner": "aibox", "mcpServers": [{"name": "x", "command": "/bin/x", "harnesses": ["claude"]}]}}
    for k, doc in samples.items():
        if not contract_problems(doc):
            problems.append(f"contract sample {k} is accepted")
    for d in ("project", "project-harness-only"):
        text = (FIX / d / ".devcontainer/devcontainer.json").read_text()
        if re.search(r"processkit", text, re.I):
            problems.append(f"{d}: the definition names processkit; the fixtures use the test product pkfix")
        for f in ("Dockerfile", "install-tools.sh"):
            if (FIX / d / ".devcontainer" / f).read_bytes() != (REPO / "examples/harnesses/.devcontainer" / f).read_bytes():
                problems.append(f"{d}/{f}: differs from examples/harnesses (R1: the shape of native-starters@v1)")
        defn = load_jsonc(FIX / d / ".devcontainer/devcontainer.json")
        if defn.get("build", {}).get("dockerfile") != "Dockerfile" or "image" in defn:
            problems.append(f"{d}: must build the pinned Dockerfile")
    harness_only = load_jsonc(FIX / "project-harness-only/.devcontainer/devcontainer.json")
    if any(not k.startswith("ghcr.io/projectious-work/aibox-features/") for k in harness_only["features"]):
        problems.append("project-harness-only: holds a Feature that aibox does not own")


def check_independence():
    """PK-150: no processkit installation, configuration or integration code. Allowed occurrences: the knowledge topic
    (internal/knowledge/), the frozen warning identifier processkit_mcp_python_warn."""
    pat = re.compile(r"processkit", re.I)
    for d in ("cmd", "internal", "features"):
        for p in sorted((REPO / d).rglob("*")):
            if not p.is_file() or p.suffix in (".png", ".tar", ".gz"):
                continue
            rel = str(p.relative_to(REPO))
            if rel.startswith("internal/knowledge/"):
                continue
            text = p.read_text(errors="ignore").replace("processkit_mcp_python_warn", "")
            if pat.search(text) or pat.search(rel):
                problems.append(f"independence: {rel} names processkit (PK-150)")
    if pat.search((REPO / "docs/specs/tool-catalog/v1/interfaces.json").read_text()):
        problems.append("independence: tool-catalog@v1 names processkit")
    for d in (REPO / "examples").iterdir():
        for p in d.rglob("*"):
            if p.is_file() and pat.search(p.name):
                problems.append(f"independence: example {p} names processkit")


def table_rows(text, first):
    return [re.match(r"\| (%s-\d+) \| (.*?) \| (.*?) \| (.*?) \|$" % first, l) for l in text.splitlines() if re.match(r"\| %s-\d+ \|" % first, l)]


def check_ledger():
    req = (SPEC / "requirements.md").read_text()
    jr = (SPEC / "journeys.md").read_text()
    iface = json.loads((SPEC / "interfaces.json").read_text())
    rows = [m for m in table_rows(req, "PK") if m]
    ids = [m.group(1) for m in rows]
    if len(set(ids)) != len(ids):
        problems.append("requirements.md: duplicate requirement id")
    retired = set(re.findall(r"PK-\d+", " ".join(
        l for l in req.split("## Retired identifiers")[1].splitlines() if l.startswith("|")))) if "## Retired identifiers" in req else set()
    ranges = re.findall(r"PK-(\d+) to PK-(\d+)", req.split("## Retired identifiers")[1]) if "## Retired identifiers" in req else []
    retired_ids = set()
    for a, b in ranges:
        retired_ids.update(f"PK-{n:03d}" for n in range(int(a), int(b) + 1))
    for m in re.finditer(r"\| (PK-\d+) \|", req.split("## Retired identifiers")[1] if "## Retired identifiers" in req else ""):
        retired_ids.add(m.group(1))
    overlap = retired_ids & set(ids)
    if overlap:
        problems.append(f"requirements.md: ids both live and retired: {sorted(overlap)[:5]}")
    for n in range(1, 150):
        i = f"PK-{n:03d}"
        if i not in set(ids) and i not in retired_ids:
            problems.append(f"requirements.md: {i} is neither live nor in the retired table")
    cited = {}
    for m in rows:
        js = re.findall(r"J-PK-\d+", m.group(4))
        if not js:
            problems.append(f"requirements.md: {m.group(1)} cites no journey")
        for j in js:
            cited.setdefault(j, set()).add(m.group(1))
    jrows = {m.group(1): m for m in re.finditer(r"^\| (J-PK-\d+) \| (Offline|Host) \| ([^|]*) \|", jr, re.M)}
    for j in cited:
        if j not in jrows:
            problems.append(f"requirements.md: cites unknown journey {j}")
    live = sorted(ids)
    for j, m in jrows.items():
        got = set()
        for part in [x.strip() for x in m.group(3).split(",")]:
            r2 = re.match(r"(PK-\d+) to (PK-\d+)", part)
            if r2:
                lo, hi = live.index(r2.group(1)), live.index(r2.group(2))
                got.update(live[lo:hi + 1])
            else:
                got.add(part)
        if got != cited.get(j, set()):
            problems.append(f"journeys.md: {j} covers {sorted(got ^ cited.get(j, set()))} differently from requirements.md")
    # v0 ledger coverage
    led = json.loads((REPO / "ledger/v0-parity/configuration.json").read_text())
    rowsl = led["rows"] if isinstance(led, dict) and "rows" in led else led
    cov = iface["v0MappingCoverage"]["covered_by_prefix"]
    cfgs = {c for r in iface["v0Mapping"] for c in r.get("cfg", [])}
    scope = re.compile(r"^CFG:(processkit\.|context\.|process\.|skills\.|agents\.|ai\.agents\.|mcp\.gateway\.|ai\.mcp\.gateway\.|local\.mcp\.gateway\.|container\.resource_thresholds\.processkit)")
    for i, r in enumerate(rowsl):
        rid = r["id"] if isinstance(r, dict) else r
        if scope.match(rid):
            key = rid
            for a, b in cov.items():
                if rid.startswith(a):
                    key = b + rid[len(a):]
            if key not in cfgs and rid not in cfgs:
                problems.append(f"interfaces.json v0Mapping: ledger row {rid} is not covered")
    for r in iface["v0Mapping"]:
        if not all(k in r for k in ("v0", "disposition", "v1", "why")) or r["disposition"] not in ("moved", "kept", "dropped"):
            problems.append(f"interfaces.json v0Mapping: bad row {r.get('v0')}")
    for i in iface["contract"]["rules"]:
        if i["id"] not in req and i["id"] not in (SPEC / "overview.md").read_text():
            problems.append(f"contract rule {i['id']} is not cited")
    for t in iface["targets"]["hostRuns"].values():
        for j in t:
            if j not in jrows or jrows[j].group(2) != "Host":
                problems.append(f"targets.hostRuns: {j} is not a host journey")
    road = json.loads(__import__("re").sub(r"^#.*$", "", (REPO / "roadmap.yaml").read_text(), flags=re.M)) if False else None
    rt = (REPO / "roadmap.yaml").read_text()
    w = iface["roadmapWording"]
    for key in ("title", "summary", "docs"):
        if json.dumps(w[key])[1:-1] not in rt:
            problems.append(f"roadmap.yaml: V1-15 {key} differs from roadmapWording (PK-169)")
    if '"specs":["processkit-integration@v1"]' not in rt:
        problems.append("roadmap.yaml: V1-15 does not name processkit-integration@v1 in specs (PK-169)")
    for f in ("scripts/spec/spec_paths.py", "scripts/spec/paths.mjs"):
        if "docs/specs/processkit-integration/v1" not in (REPO / f).read_text():
            problems.append(f"{f}: does not register the specification (PK-169)")
    for d in iface["productDeltas"]["edits"][:5]:
        f = d["file"].split(" ")[0]
        txt = (REPO / f).read_text()
        if d["was"][:40] in txt:
            problems.append(f"productDeltas: {f} still holds the old text")
    if not any(f'status = "{st}"' in (SPEC / "SPEC.toml").read_text() for st in ("draft", "frozen")):
        problems.append("SPEC.toml: status is neither draft nor frozen")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    if mode == "goldens":
        goldens()
        return
    for n, s in OWN.items():
        Draft202012Validator.check_schema(s)
    check_documents()
    check_feature()
    check_goldens()
    check_independence()
    check_ledger()
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print(f"processkit fixtures: {count['valid']} valid, {count['invalid']} invalid documents checked")


main()
