#!/usr/bin/env python3
"""A fake scripts/docs-matrix built on scripts/spec/docs_matrix_reference.py (the oracle of the fixtures).

usage: fake_docs_matrix.py MUTATIONS COMMAND... (MUTATIONS is "-" or a comma list)

Each mutation breaks one rule so that the unit tests can prove the suite notices.
"""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0, str(REPO / "scripts" / "spec"))
sys.path.insert(0, str(HERE.parents[1]))
import docs_matrix_reference as R  # noqa: E402
from dm19 import schema as JS  # noqa: E402

MUT = set(filter(None, sys.argv[1].split(","))) if sys.argv[1] != "-" else set()
ARGS = sys.argv[2:]
SPEC = Path(os.environ.get("DM_FAKE_SPEC", str(REPO / "docs/specs/docs-matrix/v1")))


def out(obj):
    sys.stdout.write(json.dumps(obj, indent=1, sort_keys=True) + "\n")


def load(p):
    return json.loads(Path(p).read_text())


def opts(args, flags=(), multi=()):
    pos, o, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            if a in flags:
                o[a] = True
                i += 1
            else:
                if a in multi:
                    o.setdefault(a, []).append(args[i + 1])
                else:
                    o[a] = args[i + 1]
                i += 2
        else:
            pos.append(a)
            i += 1
    return pos, o


def usage(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(2)


def schema_ok(m):
    return not JS.validate(m, load(SPEC / "schemas/release-manifest.schema.json"))


def manifest_check(args):
    pos, _ = opts(args)
    try:
        text = Path(pos[0]).read_text()
        m = json.loads(text)
    except (OSError, ValueError, IndexError):
        usage("cannot read the manifest")
    if not schema_ok(m):
        errs = ["schema"]
    else:
        errs = sorted(set(R.manifest_errors(m)) | set(R.manifest_text_errors(text)))
        if "candidate_id_ignores_binary" in MUT:
            errs = [e for e in errs if e != "candidate_id_mismatch"]
        if "release_order_ignored" in MUT:
            errs = [e for e in errs if e != "release_order"]
    out({"valid": not errs, "errors": errs})
    sys.exit(0 if not errs else 1)


def manifest_migrate(args):
    pos, o = opts(args)
    old, cfg, lst = load(pos[0]), load(o["--lines"]), load(o["--listing"])["files"]
    m = R.migrate_legacy(old, cfg, lst)
    if "migrate_leaks_withdrawn" in MUT:
        for ln in m["lines"]:
            ln["releases"] += list(ln["hidden"])
    sys.stdout.write(R.canonical_manifest_text(m))


def manifest_next(args):
    _, o = opts(args)
    prev, rec, stamp = load(o["--previous"]), load(o["--candidate"]), load(o["--stamp"])
    ln = next(l for l in prev["lines"] if l["line"] == rec["line"])
    ver = rec["version"]
    entry = {"candidate": {"binaries": rec["binaries"], "candidateId": R.candidate_id(ver, rec["sourceTree"], rec["binaries"]),
                           "sourceTree": rec["sourceTree"]},
             "channel": R.channel_of(ver), "docsTreeSha256": stamp["treeSha256"], "identity": "candidate", "status": "published",
             "url": prev["siteBase"] + ln["archivePath"] + ver + "/", "version": ver}
    ln["releases"].append(entry)
    ln["releases"].sort(key=lambda r: R.precedence(r["version"]), reverse=True)
    newest = ln["releases"][0]["version"]
    if ln["current"].get("release") is None or R.precedence(newest) >= R.precedence(ln["current"]["release"]):
        ln["current"]["release"] = newest
        ln["current"]["version"] = newest if ln["role"] == "stable" else "preview"
    sys.stdout.write(R.canonical_manifest_text(prev))


def menu_render(args):
    _, o = opts(args)
    m, prof = load(o["--manifest"]), load(o["--profile"])
    if "menu_shows_hidden" in MUT:
        for ln in m["lines"]:
            ln["releases"] += [dict(h) for h in ln["hidden"]]
    model = R.menu_model(m, o["--active-base"])
    if o.get("--format") == "html":
        sys.stdout.write(R.render_menu_html(model, m["siteBase"] + "releases.json", prof))
    else:
        out(model)


def nav_resolve(args):
    _, o = opts(args, flags=("--javascript",), multi=("--exists",))
    js = "--javascript" in o
    exists = set(o.get("--exists", []))
    if "nav_never_falls_back" in MUT:
        exists = exists | {o["--page-path"]}
    out(R.resolve_nav(o["--target-url"], None, o["--page-path"], exists, js))


def tree_digest(args):
    pos, o = opts(args, flags=("--root-of-line",))
    d = R.tree_digest(Path(pos[0]), exclude_archives="--root-of-line" in o)
    if "tree_digest_counts_stamp" in MUT:
        import hashlib
        d = hashlib.sha256((d + (Path(pos[0]) / "candidate.json").read_text()).encode()).hexdigest()
    print(d)


def archive_check(args):
    pos, o = opts(args)
    m, prof = load(o["--manifest"]), load(o["--profile"])
    v = R.check_archive(Path(pos[0]), m, o["--base-url"], o["--role"], o["--line"], o.get("--version"), prof,
                        Path(o["--repo"]) if "--repo" in o else None)
    if "archive_ignores_tamper" in MUT:
        v = [x for x in v if x["rule"] != "tree_digest_mismatch"]
    out({"verdict": "fail" if v else "pass", "violations": v})
    sys.exit(1 if v else 0)


def preserve_check(args):
    _, o = opts(args, flags=("--migrate",))
    deploy = {"line": o["--line"], "version": o.get("--version"), "migrate": "--migrate" in o}
    try:
        bm, am = load(o["--before-manifest"]), load(o["--after-manifest"])
        bl, al = load(o["--before-listing"])["files"], load(o["--after-listing"])["files"]
        cfg = load(o["--lines"]) if "--lines" in o else None
    except (OSError, ValueError):
        out({"verdict": "fail", "violations": [{"rule": "manifest_invalid", "path": "releases.json"}]})
        sys.exit(1)
    rep = R.preservation(deploy, bl, al, bm, am, cfg)
    if "guard_passes_unknown_schema" in MUT and am.get("schemaVersion") not in (1, 2):
        rep = {"verdict": "pass", "violations": []}
    if "guard_ignores_modes" in MUT:
        rep["violations"] = [v for v in rep["violations"] if v["rule"] != "path_mode_forbidden"]
        rep["verdict"] = "fail" if rep["violations"] else "pass"
    out(rep)
    sys.exit(0 if rep["verdict"] == "pass" or "guard_exit_zero_on_fail" in MUT else 1)


def site_audit(args):
    _, o = opts(args)
    rep = R.audit(load(o["--listing"])["files"], load(o["--manifest"]))
    out(rep)
    sys.exit(0 if rep["verdict"] == "pass" else 1)


def releases_page(args):
    _, o = opts(args)
    m = load(o["--manifest"])
    if "releases_page_lists_withdrawn" in MUT:
        for ln in m["lines"]:
            for h in ln["hidden"]:
                h["status"] = "published"
    sys.stdout.write(R.render_releases_page(m))


def empty_preview(args):
    _, o = opts(args)
    out_dir = Path(o["--out"])
    out_dir.mkdir(parents=True, exist_ok=True)
    src = SPEC / "fixtures/archives/preview-empty"
    for f in ("index.html", "candidate.json"):
        shutil.copy2(src / f, out_dir / f)


def match(args):
    _, o = opts(args)
    m = load(o["--manifest"])
    entry = next(r for ln in m["lines"] for r, _ in R.entries(ln) if r["version"] == o["--version"])
    stamp = load(Path(o["--archive"]) / "candidate.json")
    if "match_runs_binary" in MUT:
        os.system(f"sh {o['--binary']} version >/dev/null 2>&1")
    sha = R.sha256_hex(Path(o["--binary"]).read_bytes())
    rules, unchecked = R.match_candidate(entry, stamp, sha, o["--target"], o.get("--version-output"))
    out({"verdict": "fail" if rules else "pass", "rules": rules, "unchecked": unchecked})
    sys.exit(1 if rules else 0)


COMMANDS = {("manifest", "check"): manifest_check, ("manifest", "migrate"): manifest_migrate, ("manifest", "next"): manifest_next,
            ("menu", "render"): menu_render, ("nav", "resolve"): nav_resolve, ("tree-digest",): tree_digest,
            ("archive", "check"): archive_check, ("preserve", "check"): preserve_check, ("site", "audit"): site_audit,
            ("site", "releases-page"): releases_page, ("site", "empty-preview"): empty_preview, ("match",): match}

if __name__ == "__main__":
    for key, fn in COMMANDS.items():
        if tuple(ARGS[:len(key)]) == key:
            try:
                fn(ARGS[len(key):])
            except SystemExit:
                raise
            except Exception as exc:  # noqa: BLE001
                sys.stderr.write(f"internal error: {exc}\n")
                sys.exit(2)
            sys.exit(0)
    usage("unknown command")
