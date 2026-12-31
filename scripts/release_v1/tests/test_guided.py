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
GATES = ("rehearse", "scan", "docs-rehearsal")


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
                                 wait_until_public=lambda _: calls.append("public"),
                                 wait_until_immutable=lambda _: calls.append("immutable"), verify_attestation=lambda _: calls.append("attestation")), mock.patch.object(toolbox, "ensure", lambda *_: None):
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
                         ["login", "deploy-docs --migrate", "tag", "publish-oci", "public", "immutable", "publish-github", "refused"])
        self.assertEqual(self.publish(tag=COMMIT, schema=2), ["login", "tag", "public", "immutable", "publish-github", "attestation", "verify-published", "deploy-docs --version"])

    def test_a_dry_run_changes_nothing(self):
        for gate in GATES:
            self.record.step(gate, "passed")
        self.assertEqual(self.publish(dry_run=True), [])

    def test_the_release_file_waives_a_gate_of_the_older_tools(self):
        for gate in GATES:
            self.record.step(gate, "passed")
        core.write_json(self.tmp / "v1.9.0-beta.1.json", {"commit": COMMIT, "waive": {"sign": "not signed"}})
        self.assertEqual(self.publish()[3:7], ["publish-oci --waive", "public", "immutable", "publish-github --waive"])

    def test_a_candidate_of_another_commit_or_with_other_archives_is_refused(self):
        self.patch(guided.Release, "tool", lambda *_, **__: 0)
        self.release.check_candidate()
        self.release.plan = {"sha256": {"SHA256SUMS": "0" * 64}}
        with self.assertRaisesRegex(core.Refused, "do not publish"):
            self.release.check_candidate()
        self.release.commit = "b" * 40
        with self.assertRaisesRegex(core.Refused, "holds a candidate of"):
            self.release.check_candidate()

    def registry_login(self, token, scopes, allowed=True, own=False):
        environment = {"AIBOX_REGISTRY_TOKEN": token} if own else {}
        with mock.patch.dict(guided.os.environ, environment), mock.patch.object(guided, "account_of", lambda t: ("owner", scopes)), \
                mock.patch.object(guided.oci.Client, "may_push", lambda *_: (allowed, "HTTP 403")):
            if not own:
                guided.os.environ.pop("AIBOX_REGISTRY_TOKEN", None)
            guided.os.environ.pop("AIBOX_REGISTRY_USER", None)
            self.release.registry_login("gho_x" if own else token)
            return guided.os.environ["AIBOX_REGISTRY_USER"], guided.os.environ["AIBOX_REGISTRY_TOKEN"]

    def test_a_token_that_the_registry_refuses_is_found_before_the_publication(self):
        packages = ["repo", "write:packages"]
        self.assertEqual(self.registry_login("gho_a", packages), ("owner", "gho_a"))
        self.assertEqual(self.registry_login("ghp_a", ["write:packages"], own=True), ("owner", "ghp_a"))
        for token, scopes, allowed, own, says in (("github_pat_a", None, True, False, "fine-grained"), ("github_pat_a", packages, True, True, "fine-grained"),
                                                  ("ghx_a", None, True, True, "fine-grained"), ("gho_a", ["repo"], True, False, "gh auth refresh"),
                                                  ("ghp_a", ["repo", "read:packages"], True, True, "no scope write:packages"), ("ghp_a", packages, False, True, "HTTP 403")):
            with self.assertRaisesRegex(core.Refused, says) as caught:
                self.registry_login(token, scopes, allowed, own)
            self.assertNotIn(token, str(caught.exception))

    def immutable(self, states, answers):
        states, answers = iter(states), iter(answers)

        def api(*_, **__):
            state = next(states)
            return subprocess.CompletedProcess([], 0 if state else 1, state or "", "")
        with mock.patch.object(guided, "run", api), mock.patch.object(guided, "ask", lambda _: next(answers)):
            self.release.wait_until_immutable()
        self.assertEqual((list(states), list(answers)), ([], []))
        return self.release.record().last("immutable-releases")

    def test_the_release_waits_for_immutability_or_for_a_waiver(self):
        self.assertIsNone(self.immutable(["true"], []))
        self.assertIsNone(self.immutable(["false", "false", "true"], ["", "on"]))
        self.assertIsNone(self.immutable([None], ["on"]))
        self.assertEqual(self.immutable(["false"], ["without"])["outcome"], "waived")

    def attestation(self, immutable, failures=0, foreign=False):
        calls = []

        def gh(args, **_):
            calls.append(args[2])
            code = 0
            if args[2] == "verify" and calls.count("verify") <= failures:
                code = 1
            if args[2] == "verify-asset" and foreign:
                raise core.Refused("no match")
            return subprocess.CompletedProcess(args, code, immutable, "not found")
        with mock.patch.object(guided, "run", gh), mock.patch.object(toolbox, "require", lambda *_: None), mock.patch.object(guided.time, "sleep", lambda _: None):
            self.release.verify_attestation()
        return calls, self.release.record().last("attestation")["outcome"]

    def test_the_attestation_is_verified_for_every_file(self):
        self.assertEqual(self.attestation("true", failures=2)[1], "passed")
        self.assertEqual(self.attestation("true")[0][1:], ["verify", "verify-asset"])
        self.assertEqual(self.attestation("false")[1], "skipped")
        with self.assertRaisesRegex(core.Refused, "cannot be verified"):
            self.attestation("true", failures=9)
        with self.assertRaises(core.Refused):
            self.attestation("true", foreign=True)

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
