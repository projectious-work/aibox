#!/usr/bin/env python3
"""Fixture conformance of scripts/docs-matrix against every fixture of docs/specs/docs-matrix/v1 (J-DM-01 to J-DM-09, J-DM-14 c).

Every case is run through the executable, never through the library, and compared with its golden. Usage:
  python3 scripts/docs_matrix/conformance.py [--spec docs/specs/docs-matrix/v1] [--checker scripts/docs-matrix]
Prints one line per group and a total; exits 1 on any difference."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from docs_matrix import core, guard  # noqa: E402  (apply_ops and the version table only; every result comes from the executable)


class Run:
    def __init__(self, checker: Path, spec: Path):
        self.checker, self.spec, self.fx = checker, spec, spec / "fixtures"
        self.count: dict = {}
        self.failures: list = []

    def call(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.checker), *map(str, args)], capture_output=True, text=True)

    def json_call(self, *args):
        r = self.call(*args)
        try:
            return r.returncode, json.loads(r.stdout), r.stderr
        except ValueError:
            return r.returncode, None, r.stderr

    def ok(self, group: str, cond: bool, what: str):
        self.count[group] = self.count.get(group, 0) + 1
        if not cond:
            self.failures.append(f"{group}: {what}")

    def load(self, rel):
        return json.loads((self.fx / rel).read_text())


def run_all(checker: Path, spec: Path) -> Run:
    t = Run(checker, spec)
    fx = t.fx
    index = t.load("INDEX.json")
    tmp = Path(tempfile.mkdtemp(prefix="docs-matrix-conf-"))

    # ---- J-DM-02: versions go through manifest check of a manifest holding the version
    base = t.load("manifests/m03-matrix.json")
    vc = t.load("versions/cases.json")
    for c in vc["cases"]:
        m = json.loads(json.dumps(base))
        ln = [x for x in m["lines"] if x["line"] == "v1.x"][0]
        ln["releases"][0]["version"] = c["version"]
        f = tmp / "version.json"
        f.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
        rc, out, _ = t.json_call("manifest", "check", f)
        schema_ok = out is not None and out.get("errors") != ["schema"]
        t.ok("versions", schema_ok == c["valid"], f"{c['version']}: schema acceptance differs")
        parsed = core.parse_version(c["version"])
        if c["valid"]:
            t.ok("versions", parsed is not None and core.channel_of(c["version"]) == c["channel"] and f"v{parsed[0]}.x" == c["line"], c["version"])
    t.ok("versions", sorted(vc["ordering"]["input"], key=core.precedence, reverse=True) == vc["ordering"]["descending"], "ordering")

    # ---- J-DM-03: manifests
    for g in index["validate"]:
        if g["schema"] != "release-manifest":
            continue
        for f in g["valid"]:
            if "/semantic/" in f:
                continue
            rc, out, err = t.json_call("manifest", "check", fx / f)
            t.ok("manifest", rc == 0 and out == {"errors": [], "valid": True}, f"{f}: {out} {err[:80]}")
        for f in g["invalid"]:
            rc, out, err = t.json_call("manifest", "check", fx / f)
            t.ok("manifest", rc == 1 and out == {"errors": ["schema"], "valid": False}, f"{f}: {rc} {out}")
    for c in t.load("manifests/semantic-cases.json")["cases"]:
        rc, out, _ = t.json_call("manifest", "check", fx / c["file"])
        t.ok("manifest", out is not None and out["errors"] == c["errors"] and rc == 1, f"{c['id']}: {out}")
    r = t.call("manifest", "migrate", fx / "manifests/legacy-v1-shape.json", "--lines", fx / "manifests/legacy-line-config.json",
               "--listing", fx / "preservation/legacy.listing.json")
    t.ok("manifest", r.returncode == 0 and r.stdout == (fx / "manifests/legacy-v1-shape.migrated.json").read_text(), "migration golden")
    for f in [f for g in index["validate"] if g["schema"] == "release-manifest" for f in g["valid"] if "/semantic/" not in f]:
        text = (fx / f).read_text()
        t.ok("manifest", text == core.canonical_manifest_text(json.loads(text)), f"{f}: canonical")

    # ---- J-DM-04: identity and tree digests
    for rec in ("alpha-1", "beta-1"):
        r = t.load(f"candidates/{rec}.record.json")
        m = t.load("manifests/m03-matrix.json")
        ent = [e for ln in m["lines"] for e, _ in core.entries(ln) if e["version"] == r["version"]][0]
        cid = core.candidate_id(r["version"], r["sourceTree"], r["binaries"])
        t.ok("identity", ent["candidate"]["candidateId"] == cid, f"{rec} id")
        t.ok("identity", core.candidate_id(r["version"], "0" * 40, r["binaries"]) != cid, f"{rec} tree sensitivity")
    for d, flag, entry in (("alpha-1", False, "v1.1.0-alpha.1"), ("beta-1", False, "v1.1.0-beta.1"), ("preview-root", True, None)):
        rc = t.call("tree-digest", fx / "archives" / d, *(["--root-of-line"] if flag else []))
        stamp = json.loads((fx / "archives" / d / "candidate.json").read_text())
        t.ok("identity", rc.stdout.strip() == stamp["treeSha256"], f"tree-digest {d}")

    # ---- J-DM-06: menus
    for c in t.load("menus/cases.json")["cases"]:
        prof = fx / c["profile"]
        rc, model, _ = t.json_call("menu", "render", "--manifest", fx / c["manifest"], "--active-base", c["activeBaseURL"], "--profile", prof)
        t.ok("menu", model == t.load(c["model"]), f"{c['id']}: model")
        r = t.call("menu", "render", "--manifest", fx / c["manifest"], "--active-base", c["activeBaseURL"], "--profile", prof, "--format", "html")
        t.ok("menu", r.stdout == (fx / c["html"]).read_text(), f"{c['id']}: html")

    # ---- J-DM-14 c: the All releases page
    for c in t.load("releases/cases.json")["cases"]:
        r = t.call("site", "releases-page", "--manifest", fx / c["manifest"])
        t.ok("releases-page", r.stdout == (fx / c["html"]).read_text(), c["id"])

    # ---- J-DM-09: navigation
    for c in t.load("navigation/cases.json")["cases"]:
        args = ["nav", "resolve", "--target-url", c["targetUrl"], "--page-path", c["pagePath"]]
        for p in c["targetExistingPaths"]:
            args += ["--exists", p]
        if c["javascript"]:
            args.append("--javascript")
        rc, out, _ = t.json_call(*args)
        t.ok("navigation", out == c["expected"], f"{c['id']}: {out}")

    # ---- J-DM-08: preservation, migration, audit
    pc = t.load("preservation/cases.json")

    def preserve(listing_rel, manifest_rel, cases, lines_rel=None, group="preservation"):
        before = t.load(listing_rel)["files"]
        for c in cases:
            after = guard.apply_ops(before, c["ops"])
            lf = tmp / f"{c['id']}.after.listing.json"
            lf.write_text(json.dumps({"schema": "docs-matrix.site-listing/v1", "files": after}))
            am = c["manifestAfter"] or manifest_rel
            args = ["preserve", "check", "--before-listing", fx / listing_rel, "--after-listing", lf, "--before-manifest", fx / manifest_rel,
                    "--after-manifest", fx / am, "--line", c["deploy"]["line"]]
            if c["deploy"].get("version"):
                args += ["--version", c["deploy"]["version"]]
            if c["deploy"].get("migrate"):
                args.append("--migrate")
            if lines_rel:
                args += ["--lines", fx / lines_rel]
            rc, out, err = t.json_call(*args)
            t.ok(group, out == c["expected"] and rc == (0 if c["expected"]["verdict"] == "pass" else 1), f"{c['id']}: {out} rc={rc} {err[:80]}")

    preserve(pc["base"]["listing"], pc["base"]["manifest"], pc["cases"], pc["base"]["lineConfig"])
    preserve(pc["generic"]["listing"], pc["generic"]["manifest"], pc["generic"]["cases"], None, "preservation-generic")
    preserve(pc["migration"]["listing"], pc["migration"]["manifest"], pc["migration"]["cases"], pc["migration"]["lineConfig"], "migration")
    abase = t.load(pc["audit"]["listing"])["files"]
    for c in pc["audit"]["cases"]:
        lf = tmp / f"{c['id']}.audit.json"
        lf.write_text(json.dumps({"schema": "docs-matrix.site-listing/v1", "files": guard.apply_ops(abase, c["ops"])}))
        rc, out, _ = t.json_call("site", "audit", "--listing", lf, "--manifest", fx / pc["audit"]["manifest"])
        t.ok("audit", out == c["expected"] and rc == (0 if c["expected"]["verdict"] == "pass" else 1), f"{c['id']}: {out}")

    # ---- J-DM-07: archive trees
    for c in t.load("archives/cases.json")["cases"]:
        args = ["archive", "check", fx / c["dir"], "--manifest", fx / c["manifest"], "--profile", fx / c["profile"], "--role", c["role"],
                "--line", c["line"], "--base-url", c["baseURL"]]
        if c.get("version"):
            args += ["--version", c["version"]]
        if c.get("repo"):
            args += ["--repo", fx / c["repo"]]
        rc, out, err = t.json_call(*args)
        t.ok("archive", out == c["expected"] and rc == (0 if c["expected"]["verdict"] == "pass" else 1), f"{c['id']}: {out} {err[:80]}")

    # ---- J-DM-05: candidate matching (the stand-in binaries are only hashed, never run)
    for c in t.load("candidates/cases.json")["cases"]:
        args = ["match", "--manifest", fx / c["manifest"], "--version", c["version"], "--archive", fx / c["archive"],
                "--binary", fx / c["binary"], "--target", c["target"]]
        if c["versionOutput"] is not None:
            args += ["--version-output", c["versionOutput"]]
        rc, out, _ = t.json_call(*args)
        t.ok("match", out == {k: c["expected"][k] for k in ("verdict", "rules", "unchecked")} and rc == (0 if c["expected"]["verdict"] == "pass" else 1),
             f"{c['id']}: {out}")
    return t


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default=str(root / "docs/specs/docs-matrix/v1"))
    ap.add_argument("--checker", default=str(root / "scripts/docs-matrix"))
    a = ap.parse_args()
    t = run_all(Path(a.checker), Path(a.spec))
    for k, v in t.count.items():
        print(f"  {k}: {v} checks")
    total = sum(t.count.values())
    if t.failures:
        print("\n".join(t.failures), file=sys.stderr)
        print(f"docs-matrix conformance: {len(t.failures)} of {total} checks failed", file=sys.stderr)
        return 1
    print(f"docs-matrix conformance: {total} checks ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
