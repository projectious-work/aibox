"""Tests of `release-v1 prepare` and `publish`, offline. Run: python3 -B scripts/release_v1/tests/test_guided.py"""
from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from release_v1 import core, guided, toolbox

COMMIT = "a" * 40
GATES = ("rehearse", "scan", "docs-rehearsal", "sign")


class Temporary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class Guided(Temporary):
    def setUp(self):
        super().setUp()
        for target, value in ((guided, "ROOT"), (guided, "RELEASES")):
            self.patch(target, value, self.tmp)
        self.patch(guided, "say", lambda *_: None)
        self.release = guided.Release("1.9.0-beta.1", COMMIT)
        (self.release.directory / "assets").mkdir(parents=True)
        (self.release.directory / "assets/SHA256SUMS").write_text("sums\n")
        self.release.source.mkdir(parents=True)
        self.record = core.Record.create(self.release.directory, {"source": {"commit": COMMIT}})

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def publish(self, tag=None, schema=1, dry_run=False, fail=None):
        """Runs publish with every outside effect replaced; returns the names of the effects in their order."""
        calls = []

        def tool(_, name, *args, **__):
            if name != "verify":
                calls.append(" ".join([name, *(str(a) for a in args if str(a) in ("--migrate", "--waive", "--version"))]))
            if name == fail:
                raise core.Refused("no")
            if name in ("publish-oci", "publish-github"):
                self.release.record().step(name, "passed")
        with mock.patch.multiple(guided.Release, checkout=lambda _: None, tool=tool, pages_schema=lambda _: schema, tag_commit=lambda _: tag,
                                 login=lambda _: calls.append("login"), push_tag=lambda _: calls.append("tag"),
                                 wait_until_public=lambda _: calls.append("public")), mock.patch.object(toolbox, "ensure", lambda *_: None):
            try:
                guided.publish(argparse.Namespace(version="1.9.0-beta.1", commit=COMMIT, dry_run=dry_run))
            except core.Refused:
                calls.append("refused")
        return calls

    def test_publish_needs_every_gate(self):
        for gate in GATES:
            self.assertEqual(self.publish(), ["refused"])
            self.record = self.release.record()
            self.record.step(gate, "passed")
        self.assertEqual(self.publish()[0], "login")

    def test_the_order_and_a_repeat_after_a_failure(self):
        for gate in GATES:
            self.record.step(gate, "passed")
        self.assertEqual(self.publish(fail="publish-github"),
                         ["login", "deploy-docs --migrate", "tag", "publish-oci", "public", "publish-github", "refused"])
        self.assertEqual(self.publish(tag=COMMIT, schema=2), ["login", "tag", "public", "publish-github", "verify-published", "deploy-docs --version"])

    def test_a_dry_run_changes_nothing(self):
        for gate in GATES:
            self.record.step(gate, "passed")
        self.assertEqual(self.publish(dry_run=True), [])

    def test_an_unsigned_release_needs_a_reason_and_waives_only_the_signature(self):
        for gate in GATES[:3]:
            self.record.step(gate, "passed")
        self.assertEqual(self.publish(), ["refused"])
        self.release.sign(None, "a test")
        self.assertIn("publish-oci --waive", self.publish())

    def test_a_candidate_of_another_commit_or_with_other_archives_is_refused(self):
        self.patch(guided.Release, "tool", lambda *_, **__: 0)
        self.release.check_candidate()
        self.release.plan = {"sha256": {"SHA256SUMS": "0" * 64}}
        with self.assertRaisesRegex(core.Refused, "do not publish"):
            self.release.check_candidate()
        self.release.commit = "b" * 40
        with self.assertRaisesRegex(core.Refused, "holds a candidate of"):
            self.release.check_candidate()

    def test_a_signature_from_elsewhere_is_taken_over_only_when_it_fits(self):
        sums, key = self.release.directory / "assets/SHA256SUMS", self.tmp / "key"
        self.patch(guided.Path, "home", lambda: self.tmp)
        with self.assertRaisesRegex(core.Refused, "no SSH key"):
            self.release.sign(None, None)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", guided.SIGNATURE_NAMESPACE, sums], check=True, capture_output=True)
        good = sums.read_text()
        sums.write_text("other\n")
        with self.assertRaisesRegex(core.Refused, "is not a signature"):
            self.release.sign(None, None)
        sums.write_text(good)
        self.release.sign(None, None)
        self.assertTrue(self.release.passed("sign"))
        self.assertRegex(self.release.record().last("sign")["key"], "^SHA256:")

    def test_a_tag_on_another_commit_stops(self):
        with mock.patch.object(guided.Release, "tag_commit", lambda _: "b" * 40), self.assertRaisesRegex(core.Refused, "nothing was published"):
            self.release.push_tag()

    def test_the_release_commit_comes_from_the_file_or_the_option(self):
        with self.assertRaisesRegex(core.Refused, "--commit"):
            guided.Release("1.9.0")
        core.write_json(self.tmp / "v1.9.0.json", {"commit": "b" * 40})
        self.assertEqual(guided.Release("v1.9.0").commit, "b" * 40)
        with self.assertRaises(core.Refused):
            guided.Release("1.9.0", COMMIT)


class Toolbox(Temporary):
    def archive(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            for name in ("bin/go", "src/_go.mod", "pkg/tool/linux/compile", "VERSION"):
                z.writestr(f"golang.org/toolchain@v0/{name}", name)
        return data.getvalue()

    def test_the_go_toolchain_is_checked_and_unpacked(self):
        data = self.archive()
        with self.assertRaisesRegex(core.Refused, "checksum"):
            toolbox.unpack_go(data, "h1:other", self.tmp / "go")
        self.assertFalse((self.tmp / "go").exists())
        toolbox.unpack_go(data, toolbox.go_module_sum(zipfile.ZipFile(io.BytesIO(data))), self.tmp / "go")
        self.assertTrue((self.tmp / "go/src/go.mod").is_file())
        self.assertEqual((self.tmp / "go/bin/go").stat().st_mode & 0o111, 0o111)
        self.assertEqual((self.tmp / "go/VERSION").stat().st_mode & 0o111, 0)

    def test_the_hugo_version_is_the_one_of_the_gate_image(self):
        self.assertIn(f"ARG HUGO_VERSION={toolbox.HUGO_VERSION}\n", (ROOT / "tools/docs-build/Containerfile").read_text())

    def test_macos_gets_the_brew_command(self):
        with mock.patch.object(toolbox.platform, "system", lambda: "Darwin"), self.assertRaisesRegex(core.Refused, "brew install go"):
            toolbox.provide("go", self.tmp, lambda _: None)


if __name__ == "__main__":
    unittest.main()
