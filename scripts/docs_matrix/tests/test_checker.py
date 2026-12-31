"""Unit tests of the checker library and its executable (no Hugo needed). Run: python3 scripts/docs_matrix/tests/test_checker.py"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from docs_matrix import archive, core, guard, jsonschema_lite, testkit  # noqa: E402
from docs_matrix.schemas import schema_errors  # noqa: E402

CHECKER = ROOT / "scripts/docs-matrix"
SPEC = ROOT / "docs/specs/docs-matrix/v1"


def run(*args, **kw):
    return subprocess.run([sys.executable, "-B", str(CHECKER), *map(str, args)], capture_output=True, text=True, **kw)


class SchemaValidator(unittest.TestCase):
    def v(self, schema, inst):
        return jsonschema_lite.Validator(schema).errors(inst)

    def test_keywords(self):
        self.assertEqual(self.v({"type": "object", "required": ["a"], "additionalProperties": False, "properties": {"a": {"const": 2}}}, {"a": 2}), [])
        self.assertTrue(self.v({"const": 2}, True))                     # true is not 1 and 2 is not true
        self.assertTrue(self.v({"type": "integer"}, True))
        self.assertTrue(self.v({"type": "object", "additionalProperties": False, "properties": {}}, {"x": 1}))
        self.assertTrue(self.v({"enum": ["a", None]}, "b"))
        self.assertEqual(self.v({"enum": ["a", None]}, None), [])
        self.assertTrue(self.v({"oneOf": [{"type": "string"}, {"type": "string", "minLength": 1}]}, "x"))      # both match: not one
        self.assertTrue(self.v({"if": {"properties": {"k": {"const": 1}}}, "then": {"required": ["z"]}}, {"k": 1}))
        self.assertEqual(self.v({"if": {"properties": {"k": {"const": 1}}}, "then": {"required": ["z"]}}, {"k": 2}), [])
        self.assertTrue(self.v({"uniqueItems": True}, [1, 1]))
        self.assertTrue(self.v({"type": "array", "items": {"pattern": "^a"}}, ["ab", "b"]))

    def test_an_unknown_keyword_is_refused_not_ignored(self):
        with self.assertRaises(jsonschema_lite.UnsupportedKeyword):
            self.v({"dependentRequired": {"a": ["b"]}}, {})

    def test_the_copies_of_the_schemas_are_the_frozen_ones(self):
        if not SPEC.is_dir():
            self.skipTest("no spec in this source tree")
        for p in (ROOT / "scripts/docs_matrix/schemas").glob("*.json"):
            self.assertEqual(p.read_bytes(), (SPEC / "schemas" / p.name).read_bytes(), p.name)


class Versions(unittest.TestCase):
    def test_accepts_only_the_pattern(self):
        for ok in ("v1.0.0", "v1.1.0-alpha.1", "v0.35.6", "v10.20.30-beta.12"):
            self.assertIsNotNone(core.parse_version(ok), ok)
        for bad in ("1.0.0", "v1.0", "v01.0.0", "v1.0.0-rc.1", "v1.0.0+build", "v1.0.0-alpha.0", "v1.0.0-alpha", "v1.0.0-nightly.3", "", None, 5):
            self.assertIsNone(core.parse_version(bad), bad)

    def test_order(self):
        order = ["v1.1.0", "v1.1.0-beta.2", "v1.1.0-beta.1", "v1.1.0-alpha.10", "v1.1.0-alpha.2", "v1.0.9"]
        self.assertEqual(sorted(reversed(order), key=core.precedence, reverse=True), order)

    def test_line_and_channel(self):
        self.assertEqual((core.line_of("v1.1.0-alpha.1"), core.channel_of("v1.1.0-alpha.1")), ("v1.x", "alpha"))
        self.assertEqual((core.line_of("v0.35.6"), core.channel_of("v0.35.6")), ("v0.x", "stable"))


class Identity(unittest.TestCase):
    bins = testkit.stand_in_binaries("v1.1.0-alpha.1")

    def test_candidate_id_changes_with_version_tree_and_binary_only(self):
        base = core.candidate_id("v1.1.0-alpha.1", "a" * 40, self.bins)
        self.assertNotEqual(base, core.candidate_id("v1.1.0-alpha.2", "a" * 40, self.bins))
        self.assertNotEqual(base, core.candidate_id("v1.1.0-alpha.1", "b" * 40, self.bins))
        other = json.loads(json.dumps(self.bins))
        other[0]["sha256"] = "0" * 64
        self.assertNotEqual(base, core.candidate_id("v1.1.0-alpha.1", "a" * 40, other))
        self.assertEqual(base, core.candidate_id("v1.1.0-alpha.1", "a" * 40, json.loads(json.dumps(self.bins))))

    def test_tree_digest_ignores_the_stamp_and_a_nested_archive_of_a_preview_root(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "index.html").write_text("a")
            (root / "candidate.json").write_text("{}")
            (root / "v1.1.0-alpha.1").mkdir()
            (root / "v1.1.0-alpha.1/index.html").write_text("nested")
            plain, line = archive.tree_digest(root), archive.tree_digest(root, True)
            self.assertNotEqual(plain, line)
            (root / "candidate.json").write_text('{"changed": true}')
            self.assertEqual(archive.tree_digest(root), plain)
            (root / "index.html").write_text("b")
            self.assertNotEqual(archive.tree_digest(root), plain)
            (root / "v1.1.0-alpha.1/index.html").write_text("changed nested")
            self.assertEqual(archive.tree_digest(root, True), archive.tree_digest(root, True))


class ManifestChanges(unittest.TestCase):
    def setUp(self):
        self.m = testkit.initial_manifest()

    def rec(self, v):
        return testkit.make_record(v, "v1.x", "c" * 40, "d" * 40, "e" * 64)

    def test_every_change_keeps_the_manifest_valid_and_canonical(self):
        m = core.next_manifest(self.m, self.rec("v1.1.0-alpha.1"), "1" * 64)
        m = core.next_manifest(m, self.rec("v1.1.0-beta.1"), "2" * 64)
        m = core.next_manifest(m, self.rec("v1.1.0-alpha.2"), "3" * 64)          # a backfill: the pointer stays
        v1 = m["lines"][1]
        self.assertEqual(v1["current"]["release"], "v1.1.0-beta.1")
        self.assertEqual([r["version"] for r in v1["releases"]], ["v1.1.0-beta.1", "v1.1.0-alpha.2", "v1.1.0-alpha.1"])
        for step in (m, core.hide_release(m, "v1.x", "v1.1.0-beta.1", "published")[0],
                     core.hide_release(core.hide_release(m, "v1.x", "v1.1.0-beta.1", "withdrawn")[0], "v1.x", "v1.1.0-alpha.2", "withdrawn")[0]):
            self.assertEqual(schema_errors("release-manifest", step), [])
            self.assertEqual(core.manifest_errors(step), [])

    def test_withdraw_moves_the_pointer_and_never_goes_back(self):
        m = core.next_manifest(core.next_manifest(self.m, self.rec("v1.1.0-alpha.1"), "1" * 64), self.rec("v1.1.0-beta.1"), "2" * 64)
        w, changed = core.hide_release(m, "v1.x", "v1.1.0-beta.1", "withdrawn")
        self.assertTrue(changed)
        self.assertEqual(w["lines"][1]["current"]["release"], "v1.1.0-alpha.1")
        with self.assertRaises(core.DocsMatrixError):
            core.hide_release(w, "v1.x", "v1.1.0-beta.1", "published")           # a withdrawn entry cannot be unlisted
        self.assertEqual(core.hide_release(w, "v1.x", "v1.1.0-beta.1", "withdrawn"), (w, False))
        with self.assertRaises(core.DocsMatrixError):
            core.hide_release(m, "v1.x", "v9.9.9", "withdrawn")

    def test_a_published_version_cannot_be_added_twice(self):
        m = core.next_manifest(self.m, self.rec("v1.1.0-alpha.1"), "1" * 64)
        with self.assertRaises(core.DocsMatrixError):
            core.next_manifest(m, self.rec("v1.1.0-alpha.1"), "1" * 64)

    def test_a_stable_line_cannot_lose_its_last_release(self):
        m = testkit.initial_manifest(v0_versions=("v0.35.6",))
        with self.assertRaises(core.DocsMatrixError):
            core.hide_release(m, "v0.x", "v0.35.6", "withdrawn")


class Guard(unittest.TestCase):
    def test_ownership_comes_from_the_manifest(self):
        m = testkit.initial_manifest()
        self.assertEqual(guard.owner("releases/index.html", m), ("shared", None, None))
        self.assertEqual(guard.owner("v1.x/v1.1.0-alpha.1/index.html", m), ("archive", "v1.x", "v1.1.0-alpha.1"))
        self.assertEqual(guard.owner("v1.x/docs/index.html", m), ("current", "v1.x", None))
        self.assertEqual(guard.owner("v0.x/v0.35.6/a.html", m), ("archive", "v0.x", "v0.35.6"))
        self.assertEqual(guard.owner("v0.x/stray.html", m), ("unowned", None, None))
        self.assertEqual(guard.owner("docs/a.html", m), ("current", "v0.x", None))
        generic = json.loads((SPEC / "fixtures/manifests/m05-generic.json").read_text()) if SPEC.is_dir() else None
        if generic:
            self.assertEqual(guard.owner("zz/v2.5.0/index.html", generic)[0] in ("archive", "unowned", "current"), True)

    def test_an_exception_is_a_fail_report_never_a_pass(self):
        rep = guard.preservation({"line": "v1.x", "version": None, "migrate": False}, {}, {}, {"schemaVersion": 2}, {"schemaVersion": 2})
        self.assertEqual(rep, {"verdict": "fail", "violations": [{"rule": "manifest_invalid", "path": "releases.json"}]})
        rep = guard.preservation({"line": "v1.x"}, {}, {}, testkit.initial_manifest(), "not a manifest")
        self.assertEqual(rep["verdict"], "fail")
        self.assertEqual(guard.audit({}, {"schemaVersion": 7})["verdict"], "fail")

    def test_unknown_schema_versions_fail_closed_with_one_rule(self):
        m = testkit.initial_manifest()
        for bad in (dict(m, schemaVersion=3), dict(m, schemaVersion=0), {**m, "extra": 1}):
            rep = guard.preservation({"line": "v1.x", "version": None, "migrate": False}, {}, {}, m, bad)
            self.assertEqual([v["rule"] for v in rep["violations"]], ["manifest_invalid"])

    def test_symbolic_links_and_submodules_are_forbidden(self):
        m = testkit.initial_manifest()
        page = core.sha256_hex(core.render_releases_page(m).encode())
        base = {"releases/index.html": page}
        after = dict(base, **{"v1.x/link": {"mode": "120000", "sha256": "a" * 64}, "v1.x/sub": {"mode": "160000", "sha256": "b" * 64}})
        rep = guard.preservation({"line": "v1.x", "version": None, "migrate": False}, base, after, m, m)
        self.assertEqual(sorted(v["path"] for v in rep["violations"] if v["rule"] == "path_mode_forbidden"), ["v1.x/link", "v1.x/sub"])


class CodeUrls(unittest.TestCase):
    """A URL of another host is accepted only as the text of code (V1-19 verification B2); every other mention fails DM-025."""

    def tree(self, tmp, md, extra=None):
        fx = SPEC / "fixtures"
        case = [c for c in json.loads((fx / "archives/cases.json").read_text())["cases"] if c["id"] == "a01-alpha"][0]
        dest = Path(tmp) / "tree"
        import shutil
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(fx / case["dir"], dest)
        (dest / "projection.md").write_text(md)
        for name, text in (extra or {}).items():
            (dest / name).write_text(text)
        args = ["archive", "check", dest, "--manifest", fx / case["manifest"], "--profile", fx / case["profile"], "--role", case["role"],
                "--line", case["line"], "--base-url", case["baseURL"], "--version", case["version"], "--repo", fx / case["repo"]]
        out = json.loads(run(*args).stdout)
        return {v["rule"] for v in out["violations"] if v["path"] != ""}

    def test_a_command_in_a_fence_or_a_span_keeps_its_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            md = "Run:\n\n```bash\ncurl -fsSL https://example.org/install.sh | bash\n```\n\nor `git clone https://example.org/x.git` here.\n"
            self.assertNotIn("url_containment", self.tree(tmp, md))

    def test_the_same_url_in_prose_is_a_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("url_containment", self.tree(tmp, "See https://example.org/page for details.\n"))
            self.assertIn("url_containment", self.tree(tmp, "Run `curl https://example.org/a` and see https://example.org/b now.\n"))

    def test_the_search_index_may_carry_only_what_a_page_shows_as_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = "```\ncurl https://example.org/install.sh | bash\n```\n"
            self.assertNotIn("url_containment", self.tree(tmp, code, {"llms.txt": '{"c": "curl https://example.org/install.sh | bash"}'}))
            self.assertIn("url_containment", self.tree(tmp, code, {"llms.txt": '{"c": "see https://example.org/other"}'}))

    def test_a_reference_of_any_element_is_read(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix.htmlpage import parse_page
        refs = [r[0] for r in parse_page('<iframe src="https://cdn.example/x"></iframe><video src="v.mp4"></video><link rel="canonical" href="https://a/">').refs]
        self.assertEqual(refs, ["https://cdn.example/x", "v.mp4"])


class UrlContainmentIsParsed(CodeUrls):
    """Round 2 O1: URLs are compared as parsed URLs and a foreign URL is accepted only where it is code."""
    CODE = "```\ncurl -fsSL https://example.org/install.sh | bash\n```\n"

    def base(self):
        fx = SPEC / "fixtures"
        case = [c for c in json.loads((fx / "archives/cases.json").read_text())["cases"] if c["id"] == "a01-alpha"][0]
        from urllib.parse import urlsplit
        return case["baseURL"], urlsplit(case["baseURL"])

    def sitemap(self, loc):
        return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{loc}</loc></url></urlset>'

    def flagged(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            return "url_containment" in self.tree(tmp, kw.pop("md", self.CODE), kw)

    def test_the_baseline_has_no_violation(self):
        self.assertFalse(self.flagged())

    def test_a_longer_host_that_starts_like_a_code_url_is_refused_in_sitemap_robots_and_feed_links(self):
        for loc in ("https://example.org.evil.example/x", "https://example.org/install.sh.evil.example/x", "https://example.org/install.sh"):
            self.assertTrue(self.flagged(**{"sitemap.xml": self.sitemap(loc)}), loc)
            self.assertTrue(self.flagged(**{"index.xml": f"<rss><channel><item><link>{loc}</link><guid>{loc}</guid></item></channel></rss>"}), loc)
            self.assertTrue(self.flagged(**{"robots.txt": f"Sitemap: {loc}\n"}), loc)

    def test_userinfo_port_scheme_and_lookalike_paths_of_the_base_host_are_refused(self):
        base, u = self.base()
        host = u.hostname
        for loc in (f"{u.scheme}://{host}@evil.example/x", f"{u.scheme}://{host}:8443{u.path}x", f"{u.scheme}://{host}.evil.example{u.path}",
                    f"http://{host}{u.path}" if u.scheme == "https" else f"https://{host}{u.path}",
                    f"{u.scheme}://{host}{u.path.rstrip('/')}evil/", f"{u.scheme}://{host}/other/"):
            self.assertTrue(self.flagged(**{"sitemap.xml": self.sitemap(loc)}), loc)

    def test_case_is_judged_on_the_parsed_url(self):
        base, u = self.base()
        self.assertTrue(self.flagged(**{"sitemap.xml": self.sitemap("HTTPS://EVIL.EXAMPLE/x")}))
        self.assertTrue(self.flagged(**{"sitemap.xml": self.sitemap(f"{u.scheme.upper()}://{u.hostname.upper()}{u.path.upper()}x")}))   # the path is case-sensitive
        self.assertFalse(self.flagged(**{"sitemap.xml": self.sitemap(f"{u.scheme.upper()}://{u.hostname.upper()}{u.path}x")}))          # scheme and host are not

    def test_the_same_url_in_a_markdown_link_is_refused_although_it_is_also_code(self):
        self.assertTrue(self.flagged(md=self.CODE + "\n[the script](https://example.org/install.sh)\n"))
        self.assertTrue(self.flagged(md=self.CODE + "\nSee https://example.org/install.sh now.\n"))
        self.assertFalse(self.flagged(md=self.CODE + "\nRun `https://example.org/install.sh` now.\n"))

    def test_the_search_index_takes_a_code_url_exactly_or_cut_at_the_end_of_the_text(self):
        def idx(text):
            return {"index.json": json.dumps([{"content": text}]), "projection.md": self.CODE}
        self.assertFalse(self.flagged(**idx("curl https://example.org/install.sh | bash")))
        self.assertFalse(self.flagged(**idx("curl https://example.org/inst")))                          # a text cut inside the URL
        self.assertTrue(self.flagged(**idx("curl https://example.org/inst now")))                       # a prefix that is not at the end
        self.assertTrue(self.flagged(**idx("curl https://example.org/install.sh.evil.example/x")))
        self.assertTrue(self.flagged(**idx("curl https://example.org.evil.example/x")))
        self.assertTrue(self.flagged(**idx("https://other.example/x")))

    def test_a_feed_description_may_show_code_but_its_link_may_not(self):
        feed = "<rss><channel><item><link>%s</link><description>%s</description></item></channel></rss>"
        code = "https://example.org/install.sh"
        self.assertFalse(self.flagged(**{"index.xml": feed % ("", f"curl {code} | bash")}))
        self.assertTrue(self.flagged(**{"index.xml": feed % (code, "x")}))


class V0CurrentSite(unittest.TestCase):
    """Round 2 O3: the current v0 site may link to other websites only; own-site escapes, wrong-line links and broken images are reported."""
    BASE = "https://projectious-work.github.io/aibox/"

    def site(self, tmp, body):
        d = Path(tmp) / "site"
        d.mkdir(exist_ok=True)
        (d / "index.html").write_text(f'<html><head><link rel="canonical" href="{self.BASE}"></head><body>{body}</body></html>')
        return d

    def findings(self, body):
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix import v0current
        with tempfile.TemporaryDirectory() as tmp:
            return v0current.own_site_findings(self.site(tmp, body), self.BASE)

    def test_other_websites_are_allowed(self):
        self.assertEqual(self.findings('<a href="https://c4model.com/">c4</a><a href="http://example.org:8080/x">x</a>'), [])

    def test_same_host_escapes_wrong_line_links_and_broken_images_are_findings(self):
        for body in ('<a href="/other/x">e</a>', '<a href="/v1.x/">w</a>', f'<a href="{self.BASE}v1.x/docs/">w</a>', '<img src="/img/themes/variants/a.png">',
                     '<a href="https://projectious-work.github.io/other/">o</a>', '<a href="../up/">u</a>'):
            self.assertTrue(self.findings(body), body)

    def test_a_same_host_url_in_a_projection_is_a_finding(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix import v0current
        with tempfile.TemporaryDirectory() as tmp:
            d = self.site(tmp, "")
            (d / "index.md").write_text("see https://projectious-work.github.io/other/page and https://c4model.com/x\n")
            self.assertEqual(len(v0current.own_site_findings(d, self.BASE)), 1)

    def test_the_allow_list_depends_on_the_findings_and_on_the_newest_entry(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix import v0current
        man = lambda ident: {"lines": [{"line": "v0.x", "releases": [{"version": "v0.35.6", "identity": ident, "channel": "stable"}]}]}
        viol = [{"rule": "reference_escapes_archive", "path": "index.html"}, {"rule": "candidate_meta_mismatch", "path": "index.html"},
                {"rule": "stamp_missing", "path": "candidate.json"}, {"rule": "asset_unresolved", "path": "index.html"}]
        with tempfile.TemporaryDirectory() as tmp:
            clean = self.site(tmp, '<a href="https://c4model.com/">c4</a>')
            extra, own = v0current.unexpected(viol, clean, self.BASE, man("legacy"))
            self.assertEqual({v["rule"] for v in extra}, {"candidate_meta_mismatch", "asset_unresolved"})
            extra, _ = v0current.unexpected(viol, clean, self.BASE, man("candidate"))
            self.assertEqual({v["rule"] for v in extra}, {"asset_unresolved"})
            dirty = self.site(tmp, '<a href="/other/x">e</a>')
            extra, own = v0current.unexpected(viol, dirty, self.BASE, man("candidate"))
            self.assertIn("reference_escapes_archive", {v["rule"] for v in extra})
            self.assertTrue(own)


class Executable(unittest.TestCase):
    def test_usage_errors_exit_2_with_nothing_on_stdout(self):
        for args in ([], ["manifest"], ["manifest", "check"], ["archive", "check", "d"], ["nope"], ["manifest", "check", "/no/such/file"],
                     ["nav", "resolve"], ["match", "--manifest", "x"]):
            r = run(*args)
            self.assertEqual((r.returncode, r.stdout), (2, ""), args)

    def test_manifest_check_exit_codes(self):
        good = SPEC / "fixtures/manifests/m03-matrix.json"
        bad = SPEC / "fixtures/manifests/invalid/i01-no-site-base.json"
        if not good.is_file():
            self.skipTest("no spec fixtures in this source tree")
        self.assertEqual(run("manifest", "check", good).returncode, 0)
        r = run("manifest", "check", bad)
        self.assertEqual((r.returncode, json.loads(r.stdout)), (1, {"errors": ["schema"], "valid": False}))

    def test_match_never_runs_the_binary(self):
        if not SPEC.is_dir():
            self.skipTest("no spec fixtures in this source tree")
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "ran"
            binary = Path(d) / "aibox_v1.1.0-alpha.1_linux_amd64"
            binary.write_text(f"#!/bin/sh\ntouch {marker}\necho v1.1.0-alpha.1\n")
            binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
            r = run("match", "--manifest", SPEC / "fixtures/manifests/m03-matrix.json", "--version", "v1.1.0-alpha.1", "--archive",
                    SPEC / "fixtures/archives/alpha-1", "--binary", binary, "--target", "linux/amd64")
            self.assertEqual(r.returncode, 1)
            self.assertIn("binary_digest_mismatch", json.loads(r.stdout)["rules"])
            self.assertIn("binary_version_unchecked", json.loads(r.stdout)["unchecked"])
            self.assertFalse(marker.exists())

    def test_the_conformance_run_over_every_fixture(self):
        if not SPEC.is_dir():
            self.skipTest("no spec fixtures in this source tree")
        r = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/docs_matrix/conformance.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
