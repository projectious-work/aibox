#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Run the harness-state@v2 fixtures through the built binaries (J-HS-01, J-HS-02, J-HS-05, J-HS-06).

Usage: check-harness-fixtures.py <aibox> <aibox-harness> <aibox-harness-test> <evidence-dir>

* plan: each fixtures/plan case through `aibox inspect` and `aibox-harness plan`;
  both must equal the golden and each other after canonical serialization, and
  validate against schemas/harness-state.schema.json (HS-021, HS-022).
* merge: each fixtures/merge case against its before and after files, entry
  results, refusals and a second run that changes nothing (HS-050 to HS-060).
* path cases: the home rule and the symbolic-link refusals (M4, M13).
* launch: dry-run decisions of aibox-harness-test with stub executables.
It writes harness-fixtures-summary.json and exits non-zero on any difference.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import HARNESS_STATE

aibox, harness, harness_test = (Path(arg).resolve() for arg in sys.argv[1:4])
out = Path(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
fixtures = HARNESS_STATE / "fixtures"
schemas = {name: Draft202012Validator(json.loads((HARNESS_STATE / "schemas" / f"{name}.schema.json").read_text()),
                                      format_checker=FormatChecker())
           for name in ("harness-state", "merge-result", "launch-decision", "operation-result")}
problems: list[str] = []
summary = {"plan": 0, "merge": 0, "path": 0, "launch": 0}


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def run(argv, home, cwd=None, extra_env=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8", **(extra_env or {})}
    return subprocess.run([str(a) for a in argv], capture_output=True, text=True, env=env, cwd=cwd, timeout=60)


def validate(name, document, label):
    errors = [e.message for e in schemas[name].iter_errors(document)]
    if errors:
        problems.append(f"{label}: schema {name}: {errors[:2]}")


def project(parent: Path, definition: bytes) -> Path:
    root = parent / "project"
    (root / ".devcontainer").mkdir(parents=True)
    (root / ".devcontainer" / "devcontainer.json").write_bytes(definition)
    return root


def check_plan(workdir: Path):
    for source in sorted((fixtures / "plan").glob("*.devcontainer.json")):
        name = source.name.removesuffix(".devcontainer.json")
        expected = json.loads((fixtures / "plan" / f"{name}.expected.json").read_text())
        case = workdir / f"plan-{name}"
        case.mkdir()
        root = project(case, source.read_bytes())
        home = case / "home"
        home.mkdir()
        inspected = run([aibox, "inspect", "--context", "local", "--project", root, "--format", "json"], home)
        planned = run([harness, "plan", "--project", root, "--format", "json"], home)
        label = f"plan {name}"
        if inspected.returncode != 0 or planned.returncode != 0:
            problems.append(f"{label}: exit {inspected.returncode}/{planned.returncode}")
            continue
        result = json.loads(inspected.stdout)
        validate("operation-result", result, label)
        from_inspect = result["data"].get("harnessState")
        from_plan = json.loads(planned.stdout)
        validate("harness-state", from_plan, label)
        if canonical(from_inspect) != canonical(expected):
            problems.append(f"{label}: inspect differs from the golden")
        if canonical(from_plan) != canonical(expected):
            problems.append(f"{label}: aibox-harness plan differs from the golden")
        if canonical(from_inspect) != canonical(from_plan):
            problems.append(f"{label}: inspect and plan differ")
        summary["plan"] += 1


NATIVE = {("claude", "mcp"): ".mcp.json", ("claude", "hooks"): ".claude/settings.json",
          ("codex", "mcp"): ".codex/config.toml", ("codex", "hooks"): ".codex/hooks.json",
          ("gemini", "mcp"): ".gemini/settings.json", ("gemini", "hooks"): ".gemini/settings.json",
          ("cursor", "mcp"): ".cursor/mcp.json", ("cursor", "hooks"): ".cursor/hooks.json",
          ("pi", "mcp"): ".pi/mcp.json"}


def check_merge(workdir: Path):
    cases = json.loads((fixtures / "merge" / "cases.json").read_text())
    for case in cases:
        label = f"merge {case['id']}"
        root_dir = workdir / f"merge-{case['id']}"
        root_dir.mkdir()
        home = root_dir / "home"
        home.mkdir()
        root = project(root_dir, b"{}")
        before = case["before"]
        befores = [before] if isinstance(before, str) else (before or [])
        perfile = case["harness"] == "continue" and case["kind"] == "mcp"
        for rel in befores:
            data = (fixtures / "merge" / rel).read_bytes()
            target = root / (".continue/mcpServers/" + Path(rel).name if perfile else NATIVE[(case["harness"], case["kind"])])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        snapshot = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        args = [harness, "merge", "--project", root, "--source", fixtures / "merge" / case["source"],
                "--harness", case["harness"], "--kind", case["kind"], "--format", "json"]
        first = run(args, home)
        expected_exit = 3 if case.get("refused") else 0
        if first.returncode != expected_exit:
            problems.append(f"{label}: exit {first.returncode}, want {expected_exit}: {first.stderr[:200]}")
            continue
        result = json.loads(first.stdout)
        file = next((f for f in result["files"] if f["kind"] == case["kind"]), None)
        if file is None:
            problems.append(f"{label}: no file element")
            continue
        if case["harness"] in {"claude", "codex", "gemini", "continue", "pi", "cursor"}:
            validate("merge-result", result, label)
        if case.get("refused"):
            if file["action"] != "refused" or file["reason"] != case["refused"]:
                problems.append(f"{label}: want refusal {case['refused']}, got {file['action']}/{file['reason']}")
            if {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} != snapshot:
                problems.append(f"{label}: a refused file changed")
            summary["merge"] += 1
            continue
        got = [(e["name"], e["action"], e["reason"]) for e in file["entries"]]
        want = [(e["name"], e["action"], e["reason"]) for e in case["results"]]
        if got != want:
            problems.append(f"{label}: entries {got}, want {want}")
        after = case["after"]
        afters = [after] if isinstance(after, str) else (after or [])
        for rel in afters:
            name = (".continue/mcpServers/" + Path(rel).name) if perfile else NATIVE[(case["harness"], case["kind"])]
            actual = (root / name).read_bytes() if (root / name).exists() else None
            if actual != (fixtures / "merge" / rel).read_bytes():
                problems.append(f"{label}: {name} differs from the golden")
        for stem in case.get("deleted") or []:
            if (root / ".continue" / "mcpServers" / f"{stem}.json").exists():
                problems.append(f"{label}: {stem}.json was not deleted")
        if not afters and not case.get("deleted"):
            if {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} != snapshot:
                problems.append(f"{label}: a no-write case changed the project")
        again = json.loads(run(args, home).stdout)
        second = next(f for f in again["files"] if f["kind"] == case["kind"])
        if second["action"] != "unchanged":
            problems.append(f"{label}: second run is {second['action']}, want unchanged")
        summary["merge"] += 1


def check_paths(workdir: Path):
    cases = json.loads((fixtures / "merge" / "path-cases.json").read_text())
    source = fixtures / "merge" / "source-aibox-small.json"
    for case in cases:
        label = f"path {case['id']}"
        root_dir = Path(tempfile.mkdtemp(prefix="path-", dir=workdir)).resolve()
        for d in case["dirs"]:
            (root_dir / d).mkdir(parents=True, exist_ok=True)
        for f in case["files"]:
            (root_dir / f).parent.mkdir(parents=True, exist_ok=True)
            (root_dir / f).write_text("{}\n")
        for link in case["links"]:
            (root_dir / link["path"]).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(root_dir / link["to"], root_dir / link["path"])
        home = root_dir / case["home"]
        project_dir = root_dir / case["project"]
        harness_id = "cursor" if case["target"].startswith(".cursor") else "claude"
        kind = "hooks" if case["target"].endswith("settings.json") else "mcp"
        use = fixtures / "merge" / ("source-hooks.json" if kind == "hooks" else source.name)
        proc = run([harness, "merge", "--project", project_dir, "--source", use, "--harness", harness_id,
                    "--kind", kind, "--format", "json"], home)
        want = case["refused"]
        if want is None:
            if proc.returncode != 0:
                problems.append(f"{label}: exit {proc.returncode}")
        else:
            if proc.returncode != 3:
                problems.append(f"{label}: exit {proc.returncode}, want 3")
            else:
                got = next(f for f in json.loads(proc.stdout)["files"] if f["kind"] == kind)
                if got["action"] != "refused" or got["reason"] != want:
                    problems.append(f"{label}: {got['action']}/{got['reason']}, want refused/{want}")
        summary["path"] += 1


def check_launch(workdir: Path):
    bin_dir = workdir / "bin"
    bin_dir.mkdir()
    for name, mode in (("claude", 0o755), ("opencode", 0o644)):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / name).chmod(mode)
    root = project(workdir / "launch", json.dumps({
        "remoteUser": "aibox",
        "features": {"ghcr.io/projectious-work/aibox-features/ai/claude:1": {},
                     "ghcr.io/projectious-work/aibox-features/ai/opencode:1": {},
                     "ghcr.io/projectious-work/aibox-features/ai/gemini:1": {}},
        "customizations": {"aibox": {"harnesses": {"order": ["claude", "opencode", "gemini", "cursor"]}}},
    }).encode())
    expected = {"claude": ("exec", "launched"), "opencode": ("shell_fallback", "binary_not_executable"),
                "gemini": ("shell_fallback", "binary_missing"), "cursor": ("shell_fallback", "host_only"),
                "nosuch": ("shell_fallback", "not_in_catalog"), "aider": ("shell_fallback", "not_requested")}
    for ident, (decision, reason) in expected.items():
        proc = run([harness_test, "launch", ident, "--dry-run", "--format", "json", "--project", root,
                    "--test-bin-dir", bin_dir], workdir)
        label = f"launch {ident}"
        if proc.returncode != 0:
            problems.append(f"{label}: exit {proc.returncode}")
            continue
        got = json.loads(proc.stdout)
        validate("launch-decision", got, label)
        if (got["decision"], got["reason"]) != (decision, reason):
            problems.append(f"{label}: {got['decision']}/{got['reason']}, want {decision}/{reason}")
        summary["launch"] += 1
    shipped = run([harness, "launch", "claude", "--dry-run", "--project", root, "--test-bin-dir", bin_dir], workdir)
    if shipped.returncode != 2:
        problems.append("the shipped aibox-harness accepts --test-bin-dir")


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    check_plan(work)
    check_merge(work)
    check_paths(work)
    check_launch(work)

summary["failed"] = problems
(out / "harness-fixtures-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
for line in problems:
    print(line, file=sys.stderr)
print(f"harness fixtures: plan {summary['plan']}, merge {summary['merge']}, path {summary['path']}, "
      f"launch {summary['launch']}, failed {len(problems)}")
sys.exit(1 if problems else 0)
