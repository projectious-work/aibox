"""Command line of scripts/docs-matrix (interfaces.json checker): argument parsing and output only."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import archive, core, guard
from .core import DocsMatrixError
from .htmlpage import extract_menu  # noqa: F401  (re-exported for the tests)
from .schemas import schema_errors


class Usage(DocsMatrixError):
    pass


def out_json(obj) -> None:
    sys.stdout.write(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def read_text(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DocsMatrixError(f"cannot read {path}: {exc}") from exc


def read_json(path):
    try:
        return json.loads(read_text(path))
    except ValueError as exc:
        raise DocsMatrixError(f"{path} is not JSON: {exc}") from exc


def load_listing(path):
    doc = read_json(path)
    files = doc["files"] if isinstance(doc, dict) and "files" in doc else doc
    if not isinstance(files, dict):
        raise DocsMatrixError(f"{path} is not a site listing")
    return files


def load_profile(path):
    prof = read_json(path)
    errs = schema_errors("site-profile", prof)
    if errs:
        raise DocsMatrixError(f"{path} is not a site profile: {errs[0]}")
    return prof


def load_manifest(path):
    m = read_json(path)
    errs = schema_errors("release-manifest", m)
    if errs:
        raise DocsMatrixError(f"{path} is not a schema version 2 manifest: {errs[0]}")
    return m


def load_record(path):
    rec = read_json(path)
    errs = schema_errors("candidate-record", rec)
    if errs:
        raise DocsMatrixError(f"{path} is not a candidate record: {errs[0]}")
    return rec


# ---------------------------------------------------------------- commands
def cmd_manifest_check(a) -> int:
    text = read_text(a.file)
    try:
        doc = json.loads(text)
    except ValueError:
        out_json({"valid": False, "errors": ["schema"]})
        return 1
    if schema_errors("release-manifest", doc):
        out_json({"valid": False, "errors": ["schema"]})
        return 1
    errors = sorted(set(core.manifest_errors(doc)) | set(core.manifest_text_errors(text)))
    out_json({"valid": not errors, "errors": errors})
    return 0 if not errors else 1


def cmd_manifest_migrate(a) -> int:
    old = read_json(a.file)
    if not isinstance(old, dict) or old.get("schemaVersion") != 1:
        raise DocsMatrixError(f"{a.file} is not a schema version 1 manifest")
    sys.stdout.write(core.canonical_manifest_text(core.migrate_legacy(old, read_json(a.lines), load_listing(a.listing))))
    return 0


def cmd_manifest_next(a) -> int:
    prev = load_manifest(a.previous)
    record = load_record(a.candidate)
    stamp = read_json(a.stamp)
    if schema_errors("candidate-stamp", stamp):
        raise DocsMatrixError(f"{a.stamp} is not a candidate stamp")
    sys.stdout.write(core.canonical_manifest_text(core.next_manifest(prev, record, stamp["treeSha256"])))
    return 0


def _cmd_hide(status: str):
    def run(a) -> int:
        m, _changed = core.hide_release(load_manifest(a.file), a.line, a.version, status)
        sys.stdout.write(core.canonical_manifest_text(m))
        return 0
    return run


def cmd_menu_render(a) -> int:
    m = load_manifest(a.manifest)
    model = core.menu_model(m, a.active_base)
    if a.format == "html":
        sys.stdout.write(core.render_menu_html(model, m["siteBase"] + "releases.json", load_profile(a.profile)))
    else:
        out_json(model)
    return 0


def cmd_nav_resolve(a) -> int:
    out_json(core.resolve_nav(a.target_url, a.page_path, set(a.exists or []), a.javascript))
    return 0


def cmd_tree_digest(a) -> int:
    if not Path(a.dir).is_dir():
        raise DocsMatrixError(f"{a.dir} is not a directory")
    sys.stdout.write(archive.tree_digest(Path(a.dir), a.root_of_line) + "\n")
    return 0


def cmd_archive_check(a) -> int:
    if not Path(a.dir).is_dir():
        raise DocsMatrixError(f"{a.dir} is not a directory")
    if a.role == "archive" and not a.version:
        raise Usage("--version is required for --role archive")
    got = archive.check_archive(Path(a.dir), load_manifest(a.manifest), a.base_url, a.role, a.line, a.version,
                                load_profile(a.profile), Path(a.repo) if a.repo else None)
    rep = archive.report(got)
    out_json(rep)
    return 0 if rep["verdict"] == "pass" else 1


def _json_or_none(path):
    """A manifest of the guard: any JSON the guard can judge; text that is not JSON is judged as an invalid manifest."""
    try:
        return json.loads(read_text(path))
    except ValueError:
        return None


def cmd_preserve_check(a) -> int:
    before_l, after_l = load_listing(a.before_listing), load_listing(a.after_listing)
    before_m, after_m = _json_or_none(a.before_manifest), _json_or_none(a.after_manifest)
    cfg = read_json(a.lines) if a.lines else None
    if not (isinstance(before_m, dict) and isinstance(after_m, dict)):
        rep = {"verdict": "fail", "violations": [{"rule": "manifest_invalid", "path": "releases.json"}]}
    else:
        rep = guard.preservation({"line": a.line, "version": a.version, "migrate": a.migrate}, before_l, after_l, before_m, after_m, cfg)
    out_json(rep)
    return 0 if rep["verdict"] == "pass" else 1


def cmd_site_audit(a) -> int:
    rep = guard.audit(load_listing(a.listing), _json_or_none(a.manifest) or {})
    out_json(rep)
    return 0 if rep["verdict"] == "pass" else 1


def cmd_site_releases_page(a) -> int:
    sys.stdout.write(core.render_releases_page(load_manifest(a.manifest)))
    return 0


def cmd_site_empty_preview(a) -> int:
    from . import stamping
    m = load_manifest(a.manifest)
    stamping.write_empty_preview(Path(a.out), m, load_profile(a.profile), a.base_url,
                                 stamping.built_with(a.hugo_version, a.theme_module, a.theme_version, Path(a.profile).resolve().parent))
    return 0


def cmd_site_listing(a) -> int:
    from . import gitio
    out_json({"schema": "docs-matrix.site-listing/v1", "files": gitio.listing_of(Path(a.repo), a.rev)})
    return 0


def cmd_match(a) -> int:
    m = load_manifest(a.manifest)
    ln_entries = [r for ln in m["lines"] for r, _ in core.entries(ln) if r["version"] == a.version]
    if not ln_entries:
        raise DocsMatrixError(f"the manifest has no entry for {a.version}")
    entry = ln_entries[0]
    if entry["identity"] != "candidate":
        raise DocsMatrixError(f"{a.version} is a legacy entry: it has no candidate to match")
    stamp_path = Path(a.archive) / core.STAMP
    stamp = read_json(stamp_path)
    if schema_errors("candidate-stamp", stamp):
        raise DocsMatrixError(f"{stamp_path} is not a candidate stamp")
    try:
        digest = core.sha256_hex(Path(a.binary).read_bytes())
    except OSError as exc:
        raise DocsMatrixError(f"cannot read {a.binary}: {exc}") from exc
    rules, unchecked = archive.match_candidate(entry, stamp, digest, a.target, a.version_output)
    out_json({"verdict": "fail" if rules else "pass", "rules": rules, "unchecked": unchecked})
    return 1 if rules else 0


def cmd_stamp_write(a) -> int:
    from . import stamping
    stamping.write_stamp(a)
    return 0


def cmd_build_config(a) -> int:
    from . import buildcfg
    cfg = buildcfg.build_context(load_manifest(a.manifest), load_profile(a.profile), a.base_url,
                                 load_record(a.record) if a.record else None, a.content_path)
    buildcfg.write_config(Path(a.out), cfg)
    sys.stdout.write(cfg["params"]["docsmatrix"]["role"] + "\n")
    return 0


def cmd_build_check(a) -> int:
    from . import buildcfg
    bad = buildcfg.reserved_paths(Path(a.dir), load_manifest(a.manifest), a.base_url)
    out_json({"verdict": "fail" if bad else "pass", "reserved": bad})
    return 1 if bad else 0


def cmd_candidate_record(a) -> int:
    from . import record
    return record.run(a)


def cmd_deploy(a) -> int:
    from . import deploy
    return deploy.run(a)


# ---------------------------------------------------------------- parser
class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def build_parser() -> argparse.ArgumentParser:
    p = Parser(prog="docs-matrix", description="Checker, guard and deployment of the documentation matrix (docs-matrix@v1).")
    top = p.add_subparsers(dest="group", required=True, parser_class=Parser)

    man = top.add_parser("manifest").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = man.add_parser("check"); s.add_argument("file"); s.set_defaults(run=cmd_manifest_check)
    s = man.add_parser("migrate"); s.add_argument("file"); s.add_argument("--lines", required=True)
    s.add_argument("--listing", required=True); s.set_defaults(run=cmd_manifest_migrate)
    s = man.add_parser("next"); s.add_argument("--previous", required=True); s.add_argument("--candidate", required=True)
    s.add_argument("--stamp", required=True); s.set_defaults(run=cmd_manifest_next)
    for name, status in (("withdraw", "withdrawn"), ("unlist", "published")):
        s = man.add_parser(name); s.add_argument("file"); s.add_argument("--line", required=True)
        s.add_argument("--version", required=True); s.set_defaults(run=_cmd_hide(status))

    menu = top.add_parser("menu").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = menu.add_parser("render"); s.add_argument("--manifest", required=True); s.add_argument("--active-base", default=None)
    s.add_argument("--profile", required=True); s.add_argument("--format", choices=("model", "html"), default="model")
    s.set_defaults(run=cmd_menu_render)

    nav = top.add_parser("nav").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = nav.add_parser("resolve"); s.add_argument("--target-url", required=True); s.add_argument("--page-path", default="")
    s.add_argument("--exists", action="append"); s.add_argument("--javascript", action="store_true"); s.set_defaults(run=cmd_nav_resolve)

    s = top.add_parser("tree-digest"); s.add_argument("dir"); s.add_argument("--root-of-line", action="store_true")
    s.set_defaults(run=cmd_tree_digest)

    arc = top.add_parser("archive").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = arc.add_parser("check"); s.add_argument("dir"); s.add_argument("--manifest", required=True)
    s.add_argument("--profile", required=True); s.add_argument("--role", choices=("archive", "preview-root"), required=True)
    s.add_argument("--line", required=True); s.add_argument("--version"); s.add_argument("--base-url", required=True)
    s.add_argument("--repo"); s.set_defaults(run=cmd_archive_check)

    pre = top.add_parser("preserve").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = pre.add_parser("check")
    for opt in ("before-listing", "after-listing", "before-manifest", "after-manifest"):
        s.add_argument(f"--{opt}", required=True)
    s.add_argument("--line", required=True); s.add_argument("--version"); s.add_argument("--migrate", action="store_true")
    s.add_argument("--lines"); s.set_defaults(run=cmd_preserve_check)

    site = top.add_parser("site").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = site.add_parser("audit"); s.add_argument("--listing", required=True); s.add_argument("--manifest", required=True)
    s.set_defaults(run=cmd_site_audit)
    s = site.add_parser("releases-page"); s.add_argument("--manifest", required=True); s.set_defaults(run=cmd_site_releases_page)
    s = site.add_parser("empty-preview"); s.add_argument("--manifest", required=True); s.add_argument("--profile", required=True)
    s.add_argument("--base-url", required=True); s.add_argument("--out", required=True)
    s.add_argument("--hugo-version"); s.add_argument("--theme-module"); s.add_argument("--theme-version")
    s.set_defaults(run=cmd_site_empty_preview)
    s = site.add_parser("listing"); s.add_argument("--repo", required=True); s.add_argument("--rev", required=True)
    s.set_defaults(run=cmd_site_listing)

    s = top.add_parser("match"); s.add_argument("--manifest", required=True); s.add_argument("--version", required=True)
    s.add_argument("--archive", required=True); s.add_argument("--binary", required=True); s.add_argument("--target", required=True)
    s.add_argument("--version-output"); s.set_defaults(run=cmd_match)

    s = top.add_parser("stamp").add_subparsers(dest="cmd", required=True, parser_class=Parser).add_parser("write")
    s.add_argument("dir"); s.add_argument("--manifest", required=True); s.add_argument("--profile", required=True)
    s.add_argument("--base-url", required=True); s.add_argument("--record"); s.add_argument("--role", choices=("archive", "preview-root"))
    s.add_argument("--line"); s.add_argument("--hugo-version"); s.add_argument("--theme-module"); s.add_argument("--theme-version")
    s.set_defaults(run=cmd_stamp_write)

    bld = top.add_parser("build").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = bld.add_parser("config"); s.add_argument("--manifest", required=True); s.add_argument("--profile", required=True)
    s.add_argument("--base-url", required=True); s.add_argument("--record"); s.add_argument("--content-path", default="docs-site/content/")
    s.add_argument("--out", required=True); s.set_defaults(run=cmd_build_config)
    s = bld.add_parser("check"); s.add_argument("dir"); s.add_argument("--manifest", required=True)
    s.add_argument("--base-url", required=True); s.set_defaults(run=cmd_build_check)

    cand = top.add_parser("candidate").add_subparsers(dest="cmd", required=True, parser_class=Parser)
    s = cand.add_parser("record", help="write dist/candidate-<version>.json from the clean HEAD (never tags, publishes or deploys)")
    s.add_argument("--version", required=True); s.add_argument("--repo", default=".")
    s.add_argument("--binary", action="append", help="TARGET=FILE, for example linux/amd64=dist/aibox-v1.1.0-alpha.1-linux-amd64.tar.gz; repeat per target")
    s.add_argument("--targets", help="comma-separated targets the release publishes: each needs a --binary")
    s.add_argument("--journeys"); s.add_argument("--release-notes"); s.add_argument("--notes-page"); s.add_argument("--output")
    s.set_defaults(run=cmd_candidate_record)

    s = top.add_parser("deploy", help="publish one line to the publication branch (scripts/deploy-docs.sh)")
    s.add_argument("--line"); s.add_argument("--version"); s.add_argument("--candidate"); s.add_argument("--withdraw")
    s.add_argument("--unlist"); s.add_argument("--migrate", action="store_true"); s.add_argument("--yes", action="store_true")
    s.add_argument("--dry-run", action="store_true"); s.add_argument("--lines"); s.add_argument("--profile")
    s.set_defaults(run=cmd_deploy)
    return p


def main(argv=None) -> int:
    try:
        args = build_parser().parse_args(argv)
        return args.run(args)
    except DocsMatrixError as exc:
        sys.stderr.write(f"docs-matrix: {exc}\n")
        return 2
    except BrokenPipeError:
        return 2
    except Exception as exc:  # noqa: BLE001 - an unexpected failure is an error exit with nothing on stdout, never a pass
        sys.stderr.write(f"docs-matrix: internal error: {type(exc).__name__}: {exc}\n")
        return 2
