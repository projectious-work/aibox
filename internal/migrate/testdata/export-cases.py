#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema[format]==4.23.0", "referencing==0.35.1"]
# ///
"""Writes testdata/projects.json and testdata/model-plans.json for the Go tests of internal/migrate.

projects.json holds the generated v0 projects of every case of the frozen fixtures (the compact definitions of scripts/spec/migration_cases.py), so that the Go
tests need no Python. model-plans.json holds what the reference model computes for each of them (plan digest, planId, outputs with their content digests, the
finding codes); the Go tests must reproduce it. It is regenerated with:  uv run --script internal/migrate/testdata/export-cases.py
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "scripts/spec"))
import migration_cases as C  # noqa: E402
import migration_reference as R  # noqa: E402


def dump(o):
    return json.dumps(o, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main():
    projects, plans = {}, {}
    for cid, c in sorted(C.CASES.items()):
        facts = c.get("facts", {})
        projects[cid] = {"files": C.PROJECTS[cid], "facts": facts, "decisions": c["decisions"], "expect": c["expect"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            for rel, text in C.PROJECTS[cid].items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            C.materialize_extras(root, facts)
            import os
            for p in [root, *root.rglob("*")]:
                if p.is_dir():
                    os.chmod(p, 0o755)
                elif str(p.relative_to(root)) not in facts.get("modes", {}):
                    os.chmod(p, 0o644)
            case = {**c, "root": "/ROOT", "decisions": None if c["decisions"] is None else json.dumps(c["decisions"])}
            res = R.plan(root, case, None)
        if "error" in res:
            plans[cid] = {"error": res["error"]["code"]}
            continue
        p = res["plan"]
        plans[cid] = {"planId": p["planId"], "digest": p["confirmation"]["digest"],
                      "outputs": {k: R.sha(v) for k, v in sorted(res["_texts"].items())},
                      "private": {k: R.sha(v) for k, v in sorted(res["_private"].items())},
                      "codes": sorted({f["code"] for f in p["findings"]}), "findings": len(p["findings"])}
    (HERE / "projects.json").write_text(dump(projects))
    (HERE / "model-plans.json").write_text(dump(plans))
    print(len(projects), "cases;", (HERE / "projects.json").stat().st_size, "bytes of projects")


main()
