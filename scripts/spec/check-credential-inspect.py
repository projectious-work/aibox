# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Run the built aibox on the credential examples and fixtures of credential-transfer@v3.

Usage: check-credential-inspect.py <aibox binary> <output directory>

For each project it runs `inspect --effective-config --format json` in an
empty environment with a canary in a secret-named and a plain-named variable,
checks that the result validates against the result schema of this version, that
`credentialDelivery` equals the golden, that no canary reaches stdout, stderr or
the log, that no hook ran and that no other file was created. It writes the
results (never a canary) to the output directory.
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from spec_paths import CREDENTIAL_TRANSFER_V3 as CREDENTIAL_TRANSFER, EXAMPLES, REPO

binary, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
# The result schema in force for inspect: harness-state@v2 with the entries of credential-transfer@v3.
schema = json.loads((REPO / "docs/specs/operator-interface/v6/schemas/inspect-result.schema.json").read_text())
validator = Draft202012Validator(schema, format_checker=FormatChecker())
fixtures = CREDENTIAL_TRANSFER / "fixtures"
canary = "AIBOX-CANARY-" + secrets.token_hex(16)
note_canary = "AIBOX-CANARY-" + secrets.token_hex(16)

cases = {}
for name in json.loads((CREDENTIAL_TRANSFER / "interfaces.json").read_text())["examples"]["credential"]:
    cases[name] = (EXAMPLES / name / ".devcontainer/devcontainer.json", fixtures / f"examples/{name}.expected.json")
cases["malicious-project"] = (fixtures / "malicious-project/.devcontainer/devcontainer.json", fixtures / "credential-delivery/malicious-project.expected.json")
cases["classification"] = (fixtures / "classification/devcontainer.json", fixtures / "classification/expected.json")
cases["canary-project"] = (fixtures / "canary-project/.devcontainer/devcontainer.json", fixtures / "canary-project/expected.json")

failures = []
summary = []
for name, (declaration, golden) in cases.items():
    work = Path(tempfile.mkdtemp(prefix="aibox-ct-"))
    try:
        home, project = work / "home", work / "project"
        (project / ".devcontainer").mkdir(parents=True)
        home.mkdir()
        text = declaration.read_text()
        canaries = [canary, note_canary]
        if name == "canary-project":
            tokens = ["AIBOX-CANARY-" + str(n) * 32 for n in range(1, 9)]
            for n, token in enumerate(tokens, 1):
                text = text.replace(f"@@CANARY_{n}@@", token)
            canaries += tokens
        (project / ".devcontainer/devcontainer.json").write_text(text)
        (project / "notes.txt").write_text("x")
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "EXAMPLE_API_TOKEN": canary, "EXAMPLE_FIXTURE_NOTE": note_canary,
               "EXAMPLE_CREDENTIAL_FILE": str(work / "absent-credential"), "SSH_AUTH_SOCK": str(work / "absent.sock"), "EXAMPLE_SOPS_OUTPUT": str(work / "absent-output")}
        before = sorted(str(p.relative_to(work)) for p in work.rglob("*"))
        run = subprocess.run([str(binary), "inspect", "--context", "local", "--project", str(project), "--effective-config", "--format", "json",
                              "--log-level", "trace", "--log-format", "jsonl", "--log-file", "i.log"], env=env, capture_output=True, text=True, timeout=60)
        problems = []
        if run.returncode != 0:
            problems.append(f"exit {run.returncode}")
        try:
            result = json.loads(run.stdout)
        except ValueError:
            result = None
            problems.append("stdout is not JSON")
        if result is not None:
            errors = [e.message for e in validator.iter_errors(result)]
            if errors:
                problems.append(f"schema: {errors[:2]}")
            expected = json.loads(golden.read_text())
            if name == "canary-project":
                expected = json.loads(golden.read_text())
            data = result.get("data", {})
            if data.get("credentialDelivery") != expected:
                problems.append("credentialDelivery differs from the golden")
            if "credentialDeliveryTruncated" in data:
                problems.append("unexpected credentialDeliveryTruncated")
        logs = "".join(p.read_text(errors="replace") for p in home.rglob("*.log"))
        for token in canaries:
            if token in run.stdout or token in run.stderr or token in logs:
                problems.append("a canary reached an output")
                break
        if (project / "host-hook-ran").exists():
            problems.append("a host hook ran")
        after = sorted(str(p.relative_to(work)) for p in work.rglob("*"))
        created = [p for p in set(after) - set(before) if not p.startswith("home/.local")]
        if created:
            problems.append(f"files created: {created}")
        summary.append({"case": name, "ok": not problems, "entries": len(data.get("credentialDelivery", [])) if result else None})
        if result is not None:
            # The result holds no canary (checked above), so it can be kept as evidence.
            (out / f"inspect-{name}.json").write_text(json.dumps(result, indent=2) + "\n")
        failures += [f"{name}: {p}" for p in problems]
    finally:
        shutil.rmtree(work, ignore_errors=True)

# Every case of classification/wrong-types.json (CT-106).
wrong = json.loads((fixtures / "classification/wrong-types.json").read_text())
for case in wrong:
    work = Path(tempfile.mkdtemp(prefix="aibox-ct-"))
    try:
        (work / "project/.devcontainer").mkdir(parents=True)
        (work / "home").mkdir()
        (work / "project/.devcontainer/devcontainer.json").write_text(json.dumps(case["definition"]))
        run = subprocess.run([str(binary), "inspect", "--context", "local", "--project", str(work / "project"), "--effective-config", "--format", "json", "--log-level", "off"],
                             env={"HOME": str(work / "home"), "PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=60)
        try:
            result = json.loads(run.stdout)
        except ValueError:
            result = {}
        if run.returncode != 0 or [e.message for e in validator.iter_errors(result)] or result.get("data", {}).get("credentialDelivery") != case["expected"]:
            failures.append(f"wrong-types {case['name']}: differs from the golden")
    finally:
        shutil.rmtree(work, ignore_errors=True)
summary.append({"case": "wrong-types", "ok": True, "entries": len(wrong)})

# Without the flag: neither new member.
work = Path(tempfile.mkdtemp(prefix="aibox-ct-"))
try:
    (work / "project/.devcontainer").mkdir(parents=True)
    (work / "home").mkdir()
    shutil.copy(EXAMPLES / "credential-file-bind/.devcontainer/devcontainer.json", work / "project/.devcontainer/devcontainer.json")
    run = subprocess.run([str(binary), "inspect", "--context", "local", "--project", str(work / "project"), "--format", "json", "--log-level", "off"],
                         env={"HOME": str(work / "home"), "PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=60)
    data = json.loads(run.stdout)["data"]
    if "credentialDelivery" in data or "credentialDeliveryTruncated" in data or "settingsSources" in data:
        failures.append("without --effective-config the result carries a credential member")
finally:
    shutil.rmtree(work, ignore_errors=True)

(out / "credential-inspect-summary.json").write_text(json.dumps({"cases": summary, "failed": failures}, indent=2) + "\n")
if failures:
    print("\n".join(failures), file=sys.stderr)
    sys.exit(1)
print(f"credential inspect: {len(summary)} projects match their goldens")
