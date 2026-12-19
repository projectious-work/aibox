"""J-DM-02 (versions), J-DM-03 (manifests), J-DM-04 (identity and digests)."""

from __future__ import annotations

import copy
import itertools
import json
import shutil
from pathlib import Path

from . import model as M
from .core import journey

CANDIDATE_BINARIES = [{"file": "aibox_x_linux_amd64", "sha256": "ab" * 32, "target": "linux/amd64"}]


def holding_manifest(base: dict, version: str, line: str, channel: str | None = None) -> dict:
    """A manifest (from m01-initial) whose line `line` shows exactly one release `version`."""
    m = copy.deepcopy(base)
    ln = M.line_of(m, line)
    url = ln["archivePath"] and m["siteBase"] + ln["archivePath"] + version + "/"
    ch = channel or M.channel_of(version)
    if ln["role"] == "stable":
        entry = {"channel": ch, "docsTreeSha256": "cd" * 32, "identity": "legacy", "status": "published", "url": url, "version": version}
    else:
        tree = "1" * 40
        entry = {"candidate": {"binaries": CANDIDATE_BINARIES, "candidateId": M.candidate_id(version, tree, CANDIDATE_BINARIES),
                               "sourceTree": tree},
                 "channel": ch, "docsTreeSha256": "cd" * 32, "identity": "candidate", "status": "published", "url": url, "version": version}
    ln["releases"] = [entry]
    ln["current"]["release"] = version
    ln["current"]["version"] = version if ln["role"] == "stable" else "preview"
    return m


def write_manifest(t, m: dict, name: str = "m.json") -> Path:
    p = t.tmp("manifest") / name
    p.write_text(M.manifest_text(m), encoding="utf-8")
    return p


def check(t, m: dict | Path, text: str | None = None):
    p = m if isinstance(m, Path) else write_manifest(t, m)
    return t.dm(["manifest", "check", p])


@journey("J-DM-02", ["DM-001", "DM-002"])
def j02(t):
    """J-DM-02 covers DM-001, DM-002: version grammar, line, channel and precedence, through `manifest check`."""
    cases = t.c.json("versions/cases.json")
    base = t.c.json("manifests/m01-initial.json")
    for case in cases["cases"]:
        v = case["version"]
        with t.case(v):
            if case["valid"]:
                line, ch = case["line"], case["channel"]
                m = holding_manifest(base, v, line)
                res = check(t, m)
                allowed = ["channel_not_allowed_on_line"] if (ch == "stable" and line == "v1.x") else []
                if t.check(res.exit in (0, 1) and res.stdout.strip() != b"", "manifest check answers", reqs="DM-001", result=res):
                    doc = res.json()
                    t.eq(doc.get("errors"), allowed, "a valid version is not rejected; only the channel-for-line rule may speak", reqs="DM-001", result=res)
                    t.eq(doc.get("valid"), not allowed, "valid is true exactly when there is no error", reqs="DM-001")
                    t.eq(res.exit, 0 if not allowed else 1, "exit status follows validity", reqs="DM-001")
                # the channel is derived from the version, the line from its major number
                other = {"alpha": "beta", "beta": "alpha", "stable": "alpha"}[ch]
                wrong = check(t, holding_manifest(base, v, line, channel=other))
                errs = wrong.json().get("errors", []) if wrong.stdout.strip() else []
                t.check("channel_mismatch" in errs, f"a channel other than {ch} is channel_mismatch", reqs="DM-001", result=wrong)
                foreign = "v0.x" if line != "v0.x" else "v1.x"
                m2 = holding_manifest(base, v, foreign)
                r2 = check(t, m2)
                e2 = r2.json().get("errors", []) if r2.stdout.strip() else []
                t.check("version_not_in_line" in e2, f"the version is not in line {foreign}", reqs="DM-001", result=r2)
            else:
                m = holding_manifest(base, "v1.1.0-alpha.1", "v1.x")
                ln = M.line_of(m, "v1.x")
                e = ln["releases"][0]
                e["version"] = v
                e["url"] = m["siteBase"] + "v1.x/" + v + "/"
                res = check(t, m)
                if t.check(res.stdout.strip() != b"", "manifest check answers for a rejected version", reqs="DM-001", result=res):
                    doc = res.json()
                    t.eq(doc.get("errors"), ["schema"], "an invalid version is a schema failure", reqs="DM-001", result=res)
                    t.eq(res.exit, 1, "exit 1 for an invalid manifest", reqs="DM-001")
    # ordering: the checker's release_order rule is precedence-descending
    order = cases["ordering"]
    desc, inp = order["descending"], order["input"]
    t.eq(sorted(inp, key=M.precedence, reverse=True), desc, "(model) the contract's precedence sorts the input into descending", reqs="DM-002")
    v1 = [v for v in desc if v.startswith("v1.")]

    def order_errors(vers: list[str]) -> list[str]:
        m = holding_manifest(base, vers[0], "v1.x")
        ln = M.line_of(m, "v1.x")
        ln["releases"] = []
        for v in vers:
            e = copy.deepcopy(holding_manifest(base, v, "v1.x", None)["lines"][1]["releases"][0])
            ln["releases"].append(e)
        res = check(t, m)
        return res.json().get("errors", []) if res.stdout.strip() else ["<no answer>"]
    with t.case("ordering"):
        t.check("release_order" not in order_errors(v1), "releases in descending precedence are in order", reqs="DM-002")
        for i in range(len(v1) - 1):
            sw = list(v1)
            sw[i], sw[i + 1] = sw[i + 1], sw[i]
            t.check("release_order" in order_errors(sw), f"{sw[i + 1]} before {sw[i]} is out of order", reqs="DM-002")
        t.check("release_order" in order_errors(list(reversed(v1))), "ascending order is out of order", reqs="DM-002")


@journey("J-DM-03", ["DM-003", "DM-010", "DM-011", "DM-012", "DM-013", "DM-014", "DM-015", "DM-016", "DM-018", "DM-030", "DM-091", "DM-093"])
def j03(t):
    """J-DM-03 covers DM-003, DM-010 to DM-016, DM-018, DM-030, DM-091, DM-093: validity, semantic codes, migration, genericity, canonical bytes."""
    c = t.c
    index = c.json("INDEX.json")
    valid_groups = [g for g in index["validate"] if g["schema"] == "release-manifest"]
    valid_files = [f for g in valid_groups for f in g["valid"] if "/semantic/" not in f]
    # (a) valid manifests
    for rel in valid_files:
        with t.case(rel):
            res = t.dm(["manifest", "check", t.fx(rel)])
            if t.check(res.stdout.strip() != b"", "manifest check answers", reqs="DM-010", result=res):
                t.eq(res.json(), {"valid": True, "errors": []}, "a valid fixture is valid", reqs=["DM-010", "DM-003"], result=res)
                t.eq(res.exit, 0, "exit 0", reqs="DM-010")
    sem = c.json("manifests/semantic-cases.json")
    for case in sem["cases"]:
        with t.case(case["id"]):
            res = t.dm(["manifest", "check", t.fx(case["file"])])
            if t.check(res.stdout.strip() != b"", "manifest check answers", reqs="DM-010", result=res):
                t.eq(res.json().get("errors"), sorted(case["errors"]), "exactly the listed semantic codes", reqs=["DM-011", "DM-012", "DM-013"], result=res)
                t.eq(res.json().get("valid"), False, "valid is false", reqs="DM-011")
                t.eq(res.exit, 1, "exit 1", reqs="DM-011")
    # (b) invalid fixtures
    for rel in sorted(g for grp in valid_groups for g in grp["invalid"]):
        with t.case(rel):
            res = t.dm(["manifest", "check", t.fx(rel)])
            if t.check(res.stdout.strip() != b"", "manifest check answers", reqs="DM-010", result=res):
                t.eq(res.json(), {"valid": False, "errors": ["schema"]}, "a schema failure is exactly ['schema']", reqs=["DM-010", "DM-014", "DM-015"], result=res)
                t.eq(res.exit, 1, "exit 1", reqs="DM-010")
    # (c) migration
    with t.case("migration"):
        res = t.dm(["manifest", "migrate", t.fx("manifests/legacy-v1-shape.json"), "--lines", t.fx("manifests/legacy-line-config.json"),
                    "--listing", t.fx("preservation/legacy.listing.json")])
        golden = c.path("manifests/legacy-v1-shape.migrated.json").read_bytes()
        t.check(res.exit == 0 and res.stdout == golden, "the migration equals the golden byte for byte", reqs=["DM-018", "DM-016"], result=res)
        mig = json.loads(golden)
        for ln in mig["lines"]:
            ids = {(r["version"], r["identity"], r["status"]) for r in ln["releases"] + ln["hidden"]}
            if ln["role"] == "preview":
                t.check(ln["releases"] == [] and all(i[1:] == ("legacy", "withdrawn") for i in ids), "(golden) the old preview releases are hidden and withdrawn legacy", reqs="DM-018")
            else:
                t.check(all(i[1:] == ("legacy", "published") for i in ids) and ln["releases"], "(golden) v0 entries stay shown legacy entries with digests", reqs="DM-018")
    # (d) generic site
    with t.case("generic"):
        res = t.dm(["manifest", "check", t.fx("manifests/m05-generic.json")])
        t.check(res.stdout.strip() != b"" and res.json() == {"valid": True, "errors": []}, "the generic site passes with no product constant", reqs="DM-093", result=res)
        g = c.json("manifests/m05-generic.json")
        for ln in g["lines"]:
            t.check(ln["line"] in ("v2.x", "v3.x") and "aibox" not in json.dumps([ln["current"], [r["url"] for r, _ in M.entries(ln)]]), f"line {ln['line']} is not an aibox line", reqs="DM-093")
        bad = copy.deepcopy(g)
        bad["lines"][1]["releases"][0]["channel"] = "stable"
        res = t.dm(["manifest", "check", write_manifest(t, bad)])
        t.check(res.stdout.strip() != b"" and "channel_mismatch" in res.json().get("errors", []), "the generic site fails the same rules (channel_mismatch)", reqs="DM-093", result=res)
    # (e) canonical bytes: the writer (`manifest next`) and the text check
    with t.case("canonical"):
        for rel in valid_files:
            raw = c.path(rel).read_text(encoding="utf-8")
            t.check(raw == M.manifest_text(json.loads(raw)), f"(model) {rel} is in canonical form", reqs="DM-010")
        m1 = c.json("manifests/m01-initial.json")
        sloppy = write_manifest(t, m1)
        sloppy.write_text(json.dumps(m1, indent=4, sort_keys=True) + "\n")
        res = t.dm(["manifest", "check", sloppy])
        t.check(res.stdout.strip() != b"" and res.json().get("errors") == ["not_canonical"], "a re-indented manifest is not_canonical (checked on the text)", reqs="DM-010", result=res)
        chain = [("manifests/m01-initial.json", "candidates/alpha-1.record.json", "archives/alpha-1/candidate.json", "manifests/m02-first-alpha.json"),
                 ("manifests/m02-first-alpha.json", "candidates/beta-1.record.json", "archives/beta-1/candidate.json", "manifests/m03-matrix.json"),
                 ("manifests/m03-matrix.json", "candidates/v0-35-7.record.json", "archives/v0-new/candidate.json", "manifests/m07-after-v0-35-7.json")]
        for prev, rec, stamp, want in chain:
            with t.case(f"next -> {want}"):
                res = t.dm(["manifest", "next", "--previous", t.fx(prev), "--candidate", t.fx(rec), "--stamp", t.fx(stamp)])
                t.check(res.exit == 0 and res.stdout == c.path(want).read_bytes(), "the next manifest equals the fixture byte for byte", reqs=["DM-010", "DM-017"], result=res)
    # no manifest presents the preview line as Current or a v1 release as stable
    for rel in valid_files:
        m = c.json(rel)
        for ln in m["lines"]:
            if ln["role"] == "preview":
                bad = [r["version"] for r, _ in M.entries(ln) if r["channel"] == "stable"]
                t.check(not bad and "Current" not in ln["current"]["label"] and not [r for r in ln["releases"] if r["identity"] == "legacy"],
                        f"{rel} {ln['line']}: no stable entry, no Current label, no shown legacy entry on the preview line", reqs=["DM-091", "DM-003"])
    # exit 2 on a usage or I/O error, nothing on stdout
    with t.case("io error"):
        res = t.dm(["manifest", "check", str(t.tmp("none") / "absent.json")])
        t.check(res.exit == 2 and res.stdout == b"", "a missing file is exit 2 with nothing on stdout", reqs="DM-010", result=res)


@journey("J-DM-04", ["DM-004", "DM-021", "DM-022"])
def j04(t):
    """J-DM-04 covers DM-004, DM-021, DM-022: candidate identity and the tree digest."""
    c = t.c
    m3 = c.json("manifests/m03-matrix.json")
    by_ver = {r["version"]: r for _, r, _ in M.all_entries(m3)}
    # (a) identity
    for rel in ("candidates/alpha-1.record.json", "candidates/beta-1.record.json"):
        rec = c.json(rel)
        with t.case(rel):
            cid = M.candidate_id(rec["version"], rec["sourceTree"], rec["binaries"])
            t.eq(cid, by_ver[rec["version"]]["candidate"]["candidateId"], "(model) the identity equals the manifest's", reqs="DM-004")
            variants = {"sourceTree": ("tree", dict(rec, sourceTree="f" * 40)),
                        "binary": ("binary", dict(rec, binaries=[dict(rec["binaries"][0], sha256="0" * 64)] + rec["binaries"][1:])),
                        "version": ("version", dict(rec, version="v9.9.9-alpha.9"))}
            for name, (_, r2) in variants.items():
                t.check(M.candidate_id(r2["version"], r2["sourceTree"], r2["binaries"]) != cid, f"(model) another {name} gives another identity", reqs="DM-004")
            t.eq(M.candidate_id(rec["version"], rec["sourceTree"], rec["binaries"]), cid, "(model) sourceCommit is not part of the identity", reqs="DM-004")
            # the checker holds the manifest to the identity of the changed tree or binary
            ver = rec["version"]
            for name, field_, value in (("sourceTree", "sourceTree", "f" * 40), ("binary", "binary", "0" * 64)):
                mm = copy.deepcopy(m3)
                e = next(r for _, r, _ in M.all_entries(mm) if r["version"] == ver)
                if field_ == "sourceTree":
                    e["candidate"]["sourceTree"] = value
                else:
                    e["candidate"]["binaries"][0]["sha256"] = value
                res = t.dm(["manifest", "check", write_manifest(t, mm)])
                t.check(res.stdout.strip() != b"" and "candidate_id_mismatch" in res.json().get("errors", []),
                        f"changing the {name} without the identity is candidate_id_mismatch", reqs="DM-004", result=res)
                e["candidate"]["candidateId"] = M.candidate_id(ver, e["candidate"]["sourceTree"], e["candidate"]["binaries"])
                res = t.dm(["manifest", "check", write_manifest(t, mm)])
                t.check(res.stdout.strip() != b"" and "candidate_id_mismatch" not in res.json().get("errors", []),
                        f"the identity of the changed {name} is accepted", reqs="DM-004", result=res)
    # (b) digests
    for d, role_flag in (("alpha-1", False), ("beta-1", False), ("preview-root", True)):
        with t.case(f"tree-digest {d}"):
            root = c.path(f"archives/{d}")
            stamp = json.loads((root / "candidate.json").read_text())
            args = ["tree-digest", root] + (["--root-of-line"] if role_flag else [])
            res = t.dm(args)
            got = res.out.strip()
            t.eq(got, stamp["treeSha256"], "the digest equals the stamp", reqs=["DM-021", "DM-022"], result=res)
            t.eq(M.tree_digest(root, role_flag), stamp["treeSha256"], "(model) the contract's algorithm equals the stamp", reqs="DM-021")
            if not role_flag:
                t.eq(got, by_ver[stamp["version"]]["docsTreeSha256"], "the digest equals docsTreeSha256 of the manifest entry", reqs="DM-022")
    with t.case("preview root ignores nested archives"):
        root = c.path("archives/preview-root")
        cp = t.tmp("pr") / "root"
        shutil.copytree(root, cp)
        nested = cp / "v1.1.0-alpha.7"
        nested.mkdir()
        (nested / "index.html").write_text("<p>another archive</p>\n")
        res = t.dm(["tree-digest", cp, "--root-of-line"])
        t.eq(res.out.strip(), json.loads((root / "candidate.json").read_text())["treeSha256"], "an added nested archive directory does not change the preview-root digest", reqs="DM-022", result=res)
        res2 = t.dm(["tree-digest", cp])
        t.check(res2.out.strip() != res.out.strip(), "without --root-of-line the nested archive counts", reqs="DM-022", result=res2)
    # (c) one byte
    with t.case("one byte"):
        root = c.path("archives/alpha-1")
        base = t.dm(["tree-digest", root]).out.strip()
        cp = t.tmp("alpha") / "a"
        shutil.copytree(root, cp)
        page = cp / "docs/getting-started/index.html"
        page.write_bytes(page.read_bytes() + b" ")
        t.check(t.dm(["tree-digest", cp]).out.strip() not in ("", base), "a changed page changes the digest", reqs="DM-021")
        shutil.copy2(root / "docs/getting-started/index.html", page)
        stamp = cp / "candidate.json"
        stamp.write_bytes(stamp.read_bytes().replace(b"alpha", b"alphb", 1))
        t.eq(t.dm(["tree-digest", cp]).out.strip(), base, "a changed candidate.json does not change the digest", reqs="DM-021")
